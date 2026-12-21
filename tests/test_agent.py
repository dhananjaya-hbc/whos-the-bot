"""Agent tests with a scripted fake model: no API calls, no cost, same result every run."""

import asyncio
import random
import time

from app.bot.agent import AgentBot, run_agent_loop
from app.bot.humanizer import HumanizerConfig
from app.bot.personas import GALLE_STUDENT
from app.bot.tools import BotTools
from app.game import engine
from app.game.models import Phase
from app.game.room import Room
from app.bot import agent
from app.llm.base import ModelOverloaded, ModelResponse, QuotaExceeded, ToolCall, Usage

NO_DELAYS = HumanizerConfig(read_delay=(0, 0), ms_per_char=0, typing_jitter=(0, 0))


class FakeModel:
    provider = "fake"
    model = "fake-1"

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def generate(self, system, history, tools):
        self.calls.append({"system": system, "history": list(history), "tools": [t.name for t in tools]})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def user_message(self, text):
        return {"role": "user", "text": text}

    def tool_results_message(self, results):
        return {"role": "tool", "results": [(call.name, output) for call, output in results]}


def reply(text="", *tool_calls):
    return ModelResponse(text=text, tool_calls=list(tool_calls), usage=Usage(10, 5, 2, 15),
                         model="fake-1", message={"role": "model", "text": text})


def call(name, **args):
    return ToolCall(id=f"call-{name}", name=name, args=args)


def setup(phase=Phase.PROMPT, replies=()):
    """A started game (3 humans + bot) in `phase`, a room, and an AgentBot with a fake model."""
    rng = random.Random(5)
    game = engine.create_game("TEST", "v1", "dev", min_humans=3)
    for _ in range(3):
        engine.add_human(game)
    bot_player = engine.start_game(game, now=0, rng=rng)
    while game.phase != phase:
        engine.advance(game, now=0, rng=rng)
    room = Room(game, rng, bot_factory=None, data_dir="unused")  # room.bot stays None: no background tasks
    model = FakeModel(replies)
    bot = AgentBot(bot_player.id, rng, model, GALLE_STUDENT, NO_DELAYS)
    return game, room, bot, model


# ---------------------------------------------------------------- the loop

def test_plain_text_reply_ends_the_turn_in_one_step():
    game, room, bot, model = setup(replies=[reply("pilawoos obviously")])
    result = asyncio.run(run_agent_loop(model, "sys", "hi", BotTools(room, bot.player_id), max_steps=4))
    assert (result.text, result.stop_reason, result.steps) == ("pilawoos obviously", "text", 1)


def test_tool_call_result_is_sent_back_before_the_final_answer():
    game, room, bot, model = setup(replies=[reply("", call("recall_persona_facts")), reply("still galle lol")])
    result = asyncio.run(run_agent_loop(model, "sys", "hi", BotTools(room, bot.player_id), max_steps=4))
    assert result.tool_calls == ["recall_persona_facts"] and result.steps == 2
    tool_message = model.calls[1]["history"][-1]
    assert tool_message["role"] == "tool" and tool_message["results"][0][0] == "recall_persona_facts"
    assert result.usage == Usage(20, 10, 4, 30)  # summed over both model calls


def test_loop_stops_at_max_steps():
    game, room, bot, model = setup(replies=[reply("", call("get_game_state"))] * 4)
    result = asyncio.run(run_agent_loop(model, "sys", "hi", BotTools(room, bot.player_id), max_steps=4))
    assert (result.text, result.stop_reason, result.steps) == (None, "max_steps", 4)


def test_model_error_ends_the_turn_without_crashing():
    game, room, bot, model = setup(replies=[TimeoutError("gemini took too long")])
    result = asyncio.run(run_agent_loop(model, "sys", "hi", BotTools(room, bot.player_id), max_steps=4))
    assert result.stop_reason == "error" and "TimeoutError" in result.error


def test_unknown_tool_returns_an_error_to_the_model():
    game, room, bot, model = setup()
    output = asyncio.run(BotTools(room, bot.player_id).run(call("hack_the_game")))
    assert "error" in output


# ---------------------------------------------------------------- speaking

def test_bot_answers_the_prompt_in_persona_style():
    game, room, bot, model = setup(replies=[reply("Pilawoos, obviously.")])
    asyncio.run(bot.play_phase(room))
    assert [m.text for m in game.messages] == ["pilawoos, obviously"]
    assert game.prompt_question in model.calls[0]["history"][0]["text"]


def test_bot_never_sends_an_ai_admission():
    game, room, bot, model = setup(replies=[reply("As an AI I don't eat kottu")])
    asyncio.run(bot.play_phase(room))
    assert game.messages == []


def test_bot_can_choose_to_stay_quiet():
    game, room, bot, model = setup(replies=[reply("(skip)")])
    asyncio.run(bot.play_phase(room))
    assert game.messages == []


def test_cast_vote_is_only_offered_during_the_vote():
    game, room, bot, model = setup(phase=Phase.DISCUSSION)
    assert "cast_vote" not in [s.name for s in BotTools(room, bot.player_id).specs()]


# ---------------------------------------------------------------- voting and the mini-game

def test_bot_votes_through_the_cast_vote_tool():
    game, room, bot, model = setup(phase=Phase.VOTE)
    target = next(p for p in game.alive_players if not p.is_bot)
    model.replies = [reply("", call("cast_vote", nickname=target.nickname.upper())), reply("")]
    asyncio.run(bot.play_phase(room))
    assert game.votes[bot.player_id] == target.id
    assert bot.turns[0].result.tool_calls == ["cast_vote"]


def test_bot_falls_back_to_a_random_vote_if_the_model_does_not_vote():
    game, room, bot, model = setup(phase=Phase.VOTE, replies=[reply("hmm")])
    asyncio.run(bot.play_phase(room))
    assert bot.player_id in game.votes and game.votes[bot.player_id] != bot.player_id


def test_minigame_uses_the_model_answers():
    game, room, bot, model = setup(phase=Phase.MINIGAME, replies=[reply("```json\n[true, false, true, true, false]\n```")])
    asyncio.run(bot.play_phase(room))
    assert game.minigame_answers[bot.player_id] == [True, False, True, True, False]


def test_minigame_falls_back_to_guessing_on_a_bad_reply():
    game, room, bot, model = setup(phase=Phase.MINIGAME, replies=[reply("yes to most of them")])
    asyncio.run(bot.play_phase(room))
    assert None not in game.minigame_answers[bot.player_id]


# ---------------------------------------------------------------- request budget (free tier: 5 a minute, 20 a day)

def test_a_turn_makes_at_most_two_model_calls():
    game, room, bot, model = setup(replies=[reply("", call("recall_persona_facts")),
                                            reply("", call("get_game_state")), reply("never sent")])
    asyncio.run(bot.play_phase(room))
    assert len(model.calls) == 2


def test_last_step_only_offers_the_tools_that_finish_a_turn():
    game, room, bot, model = setup(replies=[reply("", call("recall_persona_facts")), reply("galle")])
    asyncio.run(run_agent_loop(model, "sys", "hi", BotTools(room, bot.player_id), max_steps=2))
    assert model.calls[1]["tools"] == []  # must answer now, no more lookups

    game, room, bot, model = setup(Phase.VOTE, replies=[reply("", call("get_suspicion")), reply("")])
    asyncio.run(run_agent_loop(model, "sys", "hi", BotTools(room, bot.player_id), max_steps=2))
    assert model.calls[1]["tools"] == ["cast_vote"]  # can still vote on the last step


# ---------------------------------------------------------------- overload and quota

def test_overloaded_model_is_retried_once_if_the_phase_has_time(monkeypatch):
    monkeypatch.setattr(agent, "RETRY_WAIT_S", 0)
    game, room, bot, model = setup(replies=[ModelOverloaded("503"), reply("galle obviously")])
    game.phase_ends_at = time.time() + 60
    asyncio.run(bot.play_phase(room))
    assert game.messages[-1].text == "galle obviously"
    assert bot.turns[0].result.retries == 1


def test_no_retry_when_the_phase_is_about_to_end(monkeypatch):
    monkeypatch.setattr(agent, "RETRY_WAIT_S", 0)
    game, room, bot, model = setup(replies=[ModelOverloaded("503"), reply("too late")])
    game.phase_ends_at = time.time() + 5  # not enough time for another slow call
    asyncio.run(bot.play_phase(room))
    assert len(model.calls) == 1 and bot.turns[0].result.stop_reason == "error"


def test_daily_quota_stops_model_calls_for_the_rest_of_the_game():
    game, room, bot, model = setup(replies=[QuotaExceeded("per day limit", daily=True)])
    asyncio.run(bot.play_phase(room))  # prompt: the call fails
    engine.advance(game, now=0, rng=random.Random(1))
    asyncio.run(bot.play_phase(room))  # minigame: no call, guesses instead
    assert len(model.calls) == 1
    assert [t.result.stop_reason for t in bot.turns] == ["quota", "quota"]
    assert None not in game.minigame_answers[bot.player_id]  # still played the mini-game


def test_per_minute_limit_only_fails_that_turn():
    game, room, bot, model = setup(replies=[QuotaExceeded("per minute limit", daily=False), reply("ok im back")])
    asyncio.run(bot.play_phase(room))
    asyncio.run(bot.play_phase(room))
    assert [t.result.stop_reason for t in bot.turns] == ["error", "text"]


# ---------------------------------------------------------------- game record stats

def test_game_stats_keep_each_turns_numbers():
    game, room, bot, model = setup(replies=[reply("", call("get_suspicion")), reply("Pilawoos")])
    asyncio.run(bot.play_phase(room))
    stats = bot.game_stats()
    assert stats["kind"] == "agent" and stats["model"] == "fake-1" and stats["out_of_quota"] is False
    [turn] = stats["turns"]
    assert turn["phase"] == "prompt" and turn["stop_reason"] == "text" and turn["sent_message"]
    assert turn["steps"] == 2 and turn["tool_calls"] == ["get_suspicion"]
    assert turn["total_tokens"] == 30 and turn["cancelled"] is False


def test_game_stats_mark_quota_and_cancelled_turns():
    game, room, bot, model = setup(replies=[QuotaExceeded("per day limit", daily=True)])
    asyncio.run(bot.play_phase(room))
    assert bot.game_stats()["out_of_quota"] is True
    assert bot.game_stats()["turns"][0]["error_type"] == "QuotaExceeded"

    class SlowModel(FakeModel):
        async def generate(self, system, history, tools):
            await asyncio.sleep(5)  # still "thinking" when the phase ends

    game, room, bot, model = setup()
    bot.model = SlowModel([])

    async def cancel_mid_turn():
        task = asyncio.create_task(bot.play_phase(room))
        await asyncio.sleep(0.01)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(cancel_mid_turn())
    [turn] = bot.game_stats()["turns"]
    assert turn["cancelled"] is True and turn["stop_reason"] is None and not turn["sent_message"]


# ---------------------------------------------------------------- v2: breaker and fallback lines

def test_breaker_skips_calls_after_two_failed_turns_in_a_row():
    game, room, bot, model = setup(replies=[ModelOverloaded("503")] * 2 + [reply("back again")])
    for _ in range(5):  # five prompt-phase turns
        asyncio.run(bot._speak(room, trigger="phase_start"))
    assert [t.result.stop_reason for t in bot.turns] == ["error", "error", "breaker", "breaker", "text"]
    assert len(model.calls) == 3  # the two skipped turns made no calls
    assert bot.failures_in_row == 0  # a working call closes the breaker


def test_no_retry_after_a_failed_turn(monkeypatch):
    monkeypatch.setattr(agent, "RETRY_WAIT_S", 0)
    game, room, bot, model = setup(replies=[ModelOverloaded("503")] * 3)
    game.phase_ends_at = time.time() + 60
    asyncio.run(bot._speak(room, trigger="phase_start"))  # first failure: retried once
    asyncio.run(bot._speak(room, trigger="phase_start"))  # model already failing: no retry
    assert [t.result.retries for t in bot.turns] == [1, 0]
    assert len(model.calls) == 3


def test_failed_prompt_turn_still_answers_in_persona_style():
    game, room, bot, model = setup(replies=[ModelOverloaded("503")])
    asyncio.run(bot.play_phase(room))
    [message] = game.messages
    assert message.player_id == bot.player_id
    assert message.text in {agent.style(line, True) for line in GALLE_STUDENT.fallback_answers}
    assert bot.game_stats()["turns"][0]["sent_message"] is True


def test_fallback_in_discussion_only_when_mentioned():
    game, room, bot, model = setup(Phase.DISCUSSION, replies=[ModelOverloaded("503")] * 2)
    asyncio.run(bot._speak(room, trigger="unprompted"))
    assert game.messages == []  # staying quiet in the discussion is normal
    asyncio.run(bot._speak(room, trigger="mentioned"))
    assert game.messages[-1].text in {agent.style(line, True) for line in GALLE_STUDENT.fallback_replies}


def test_fallback_lines_do_not_repeat_until_all_are_used():
    game, room, bot, model = setup()
    lines = [bot._fallback_line(Phase.PROMPT, "phase_start") for _ in GALLE_STUDENT.fallback_answers]
    assert sorted(lines) == sorted(GALLE_STUDENT.fallback_answers)


def test_slow_prompt_answer_is_dropped_for_a_fallback_before_the_phase_ends():
    class SlowModel(FakeModel):
        async def generate(self, system, history, tools):
            await asyncio.sleep(5)

    game, room, bot, model = setup()
    bot.model = SlowModel([])
    game.phase_ends_at = time.time() + agent.ANSWER_MARGIN_S + 0.2
    asyncio.run(bot._speak(room, trigger="phase_start"))
    assert bot.turns[0].result.stop_reason == "late"
    assert game.messages[-1].text in {agent.style(line, True) for line in GALLE_STUDENT.fallback_answers}
    assert bot.failures_in_row == 0  # slow isn't failing: the breaker stays closed
