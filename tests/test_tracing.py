"""Checks the spans Sentry would receive, captured in memory with a fake model.

Sentry is pointed at a fake DSN with a transport that sends nothing, and every
finished span is collected by the before_send_span hook.
"""

import asyncio
import json

import pytest
import sentry_sdk
from sentry_sdk.transport import Transport

from app.game import engine
from app.game.models import Phase
from app.tracing.setup import init_sentry
from app.tracing.spans import emit_game_summary
from tests.test_agent import call, reply, setup


class NullTransport(Transport):
    def capture_envelope(self, envelope):
        pass


@pytest.fixture
def captured():
    spans: list[dict] = []

    def keep(span, hint):
        spans.append(span)
        return span

    init_sentry("https://public@sentry.invalid/1", "dev", "v1", transport=NullTransport, before_send_span=keep)
    yield spans
    sentry_sdk.get_client().close()
    sentry_sdk.init()  # back to "no Sentry", so other tests run untraced


def collected(spans):
    sentry_sdk.flush()
    return spans


def by_op(spans, op):
    return [s for s in spans if s["attributes"].get("sentry.op") == op]


def test_bot_turn_is_one_trace_with_chat_tool_and_typing_children(captured):
    game, room, bot, model = setup(replies=[reply("", call("recall_persona_facts")), reply("galle obviously")])
    asyncio.run(bot.play_phase(room))
    spans = collected(captured)

    [agent] = by_op(spans, "gen_ai.invoke_agent")
    chats = by_op(spans, "gen_ai.chat")
    [tool] = by_op(spans, "gen_ai.execute_tool")
    [typing] = by_op(spans, "bot.humanize")

    assert agent["is_segment"] and agent["name"] == "invoke_agent Who's the Bot"
    assert len(chats) == 2
    # Model and tool spans are siblings: all direct children of the agent span.
    for child in [*chats, tool, typing]:
        assert child["parent_span_id"] == agent["span_id"]
        assert child["trace_id"] == agent["trace_id"]
    # ...and the first model call ended before the tool started.
    assert chats[0]["end_timestamp"] <= tool["start_timestamp"]

    a = agent["attributes"]
    assert a["gen_ai.conversation.id"] == game.id
    assert (a["game.id"], a["game.round"], a["game.phase"], a["bot.version"]) == (game.id, 1, "prompt", "v1")
    assert a["bot.persona"] == "galle_student" and a["bot.trigger"] == "phase_start"
    assert a["bot.message_id"] == game.messages[-1].id
    assert (a["bot.steps"], a["bot.stop_reason"], a["bot.tool_call_count"]) == (2, "text", 1)
    assert a["gen_ai.usage.input_tokens"] == 20  # summed over both model calls


def test_chat_span_has_the_documented_gen_ai_attributes(captured):
    game, room, bot, model = setup(replies=[reply("pilawoos")])
    asyncio.run(bot.play_phase(room))
    [chat] = by_op(collected(captured), "gen_ai.chat")
    a = chat["attributes"]

    assert chat["name"] == "chat fake-1"
    assert a["gen_ai.operation.name"] == "chat"
    assert (a["gen_ai.provider.name"], a["gen_ai.request.model"], a["gen_ai.response.model"]) == ("fake", "fake-1", "fake-1")
    assert (a["gen_ai.usage.input_tokens"], a["gen_ai.usage.output_tokens"]) == (10, 5)
    assert a["gen_ai.conversation.id"] == game.id
    # Lists go in as JSON strings, in Sentry's {role, parts} message format.
    messages = json.loads(a["gen_ai.input.messages"])
    assert messages[0]["role"] == "user" and game.prompt_question in messages[0]["parts"][0]["content"]
    assert json.loads(a["gen_ai.output.messages"])[0]["parts"][0]["content"] == "pilawoos"
    assert {t["name"] for t in json.loads(a["gen_ai.tool.definitions"])} >= {"get_suspicion", "get_game_state"}


def test_failed_model_call_marks_chat_and_agent_spans_as_errors(captured):
    game, room, bot, model = setup(replies=[TimeoutError("gemini took too long")])
    asyncio.run(bot.play_phase(room))
    spans = collected(captured)
    [agent] = by_op(spans, "gen_ai.invoke_agent")
    [chat] = by_op(spans, "gen_ai.chat")

    assert chat["status"] == "error" and chat["attributes"]["error.type"] == "TimeoutError"
    assert agent["status"] == "error" and agent["attributes"]["bot.stop_reason"] == "error"
    # v2: the bot still answers, with a scripted line, and the trace says so.
    assert agent["attributes"]["bot.fallback_message"] is True
    assert [m.text for m in game.messages] == [json.loads(agent["attributes"]["gen_ai.output.messages"])[0]["parts"][0]["content"]]


def test_broken_tool_call_is_marked_as_an_error(captured):
    game, room, bot, model = setup(phase=Phase.VOTE,
                                   replies=[reply("", call("cast_vote", nickname="Nobody Here")), reply("")])
    asyncio.run(bot.play_phase(room))
    [tool] = by_op(collected(captured), "gen_ai.execute_tool")
    assert tool["status"] == "error"
    assert "No player still in" in json.loads(tool["attributes"]["gen_ai.tool.call.result"])["error"]


def test_every_turn_gets_its_own_trace(captured):
    game, room, bot, model = setup(replies=[reply("one"), reply("two")])
    asyncio.run(bot.play_phase(room))
    asyncio.run(bot.play_phase(room))
    agents = by_op(collected(captured), "gen_ai.invoke_agent")
    assert len({a["trace_id"] for a in agents}) == 2


def test_turn_is_a_new_trace_even_inside_a_websocket_span(captured):
    # In the server, the bot runs inside the long-lived websocket span that the FastAPI
    # integration opens. A turn must still start its own trace, not become its child.
    game, room, bot, model = setup(replies=[reply("hi")])

    async def inside_websocket():
        with sentry_sdk.start_span(name="/ws/{code}", attributes={"sentry.op": "websocket.server"}):
            await bot.play_phase(room)

    asyncio.run(inside_websocket())
    spans = collected(captured)
    [agent] = by_op(spans, "gen_ai.invoke_agent")
    [websocket] = by_op(spans, "websocket.server")
    assert agent["is_segment"]
    assert agent["trace_id"] != websocket["trace_id"]


def test_game_summary_labels_the_message_that_gave_the_bot_away(captured):
    game, room, bot, model = setup(replies=[reply("galle obviously"), reply("lol same")])
    asyncio.run(bot.play_phase(room))
    asyncio.run(bot.play_phase(room))
    first, second = [t for t in bot.turns if t.message_id]

    # The humans catch the bot; one human blames the first message, one just guessed.
    rng = __import__("random").Random(1)
    humans = [p for p in game.alive_players if not p.is_bot]
    while game.phase != Phase.VOTE:
        engine.advance(game, now=0, rng=rng)
    for human in humans:
        engine.cast_vote(game, human.id, bot.player_id)
    engine.advance(game, now=0, rng=rng)
    engine.advance(game, now=0, rng=rng)  # -> GAVE_AWAY
    engine.submit_gave_away(game, humans[0].id, first.message_id)
    engine.submit_gave_away(game, humans[1].id, None)

    emit_game_summary(game, bot.persona.key, bot.turns)
    spans = collected(captured)
    [summary] = by_op(spans, "bot.game_summary")
    labels = {s["attributes"]["bot.message_id"]: s for s in by_op(spans, "bot.turn_label")}

    assert summary["attributes"]["game.bot_caught"] is True
    assert summary["attributes"]["game.gave_away_guesses"] == 1
    assert labels[first.message_id]["attributes"]["bot.gave_away"] is True
    assert labels[first.message_id]["attributes"]["bot.gave_away_votes"] == 1
    assert labels[second.message_id]["attributes"]["bot.gave_away"] is False
    # Each label links back to the original turn's agent span.
    link = labels[first.message_id]["links"][0]
    assert (link["trace_id"], link["span_id"]) == (first.trace_id, first.span_id)


def test_tool_span_carries_the_game_attributes(captured):
    game, room, bot, model = setup(replies=[reply("", call("get_suspicion")), reply("hmm")])
    asyncio.run(bot.play_phase(room))
    [tool] = by_op(collected(captured), "gen_ai.execute_tool")
    a = tool["attributes"]
    assert (a["game.id"], a["game.round"], a["game.phase"], a["bot.version"]) == (game.id, 1, "prompt", "v1")


def test_only_real_people_count_as_gave_away_labels(captured):
    game, room, bot, model = setup(replies=[reply("galle obviously")])
    asyncio.run(bot.play_phase(room))
    [turn] = [t for t in bot.turns if t.message_id]

    rng = __import__("random").Random(1)
    real, sim, _ = [p for p in game.alive_players if not p.is_bot]
    sim.is_sim = True
    while game.phase != Phase.VOTE:
        engine.advance(game, now=0, rng=rng)
    for human in (real, sim, _):
        engine.cast_vote(game, human.id, bot.player_id)
    engine.advance(game, now=0, rng=rng)
    engine.advance(game, now=0, rng=rng)  # -> GAVE_AWAY
    engine.submit_gave_away(game, sim.id, turn.message_id)  # only the scripted player blames it

    emit_game_summary(game, bot.persona.key, bot.turns)
    spans = collected(captured)
    [summary] = by_op(spans, "bot.game_summary")
    [label] = by_op(spans, "bot.turn_label")
    assert (summary["attributes"]["game.real_humans"], summary["attributes"]["game.sim_players"]) == (2, 1)
    assert label["attributes"]["bot.gave_away"] is False  # not a human label
    assert label["attributes"]["bot.gave_away_votes"] == 0
    assert label["attributes"]["bot.gave_away_sim_votes"] == 1
