"""Helpers that create Sentry Agent Tracing spans with the documented names and attributes.

Span tree for one bot turn:

    invoke_agent Who's the Bot          (sentry.op = gen_ai.invoke_agent)
    ├─ chat <model>                     (gen_ai.chat)
    ├─ execute_tool <tool>              (gen_ai.execute_tool)   <- sibling of chat, not its child
    ├─ chat <model>
    └─ bot.typing                       (bot.humanize)          <- the deliberate humanizer delay

Attribute values must be primitives (str, int, float, bool). Lists and dicts go
in as JSON strings, which Sentry parses for display.

Docs: https://docs.sentry.io/platforms/python/agent-tracing/manual-instrumentation/
"""

import asyncio
import json
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

import sentry_sdk
import sentry_sdk.ai

from app.game.models import Game
from app.llm.base import ChatModel, ModelResponse, ToolCall, ToolSpec

if TYPE_CHECKING:
    from app.bot.agent import TurnRecord

AGENT_NAME = "Who's the Bot"


def to_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


@contextmanager
def _span(name: str, attributes: dict, links: list[dict] | None = None, root: bool = False) -> Iterator[Any]:
    """A span that is marked `cancelled` rather than failed when a phase ends mid-turn.

    The room cancels the bot's task when the phase changes. That's normal game
    flow, not an error, so it shouldn't show up red in Sentry.

    `root=True` starts a new segment even if another span is active (by default the
    SDK makes the active span the parent, whatever new_trace() says).
    """
    kwargs = {"parent_span": None} if root else {}
    span = sentry_sdk.start_span(name=name, attributes=attributes, links=links, **kwargs)
    span.__enter__()
    try:
        yield span
    except asyncio.CancelledError:
        span.set_attribute("bot.cancelled", True)
        span.__exit__(None, None, None)
        raise
    except BaseException as error:
        span.set_attribute("error.type", type(error).__name__)
        span.__exit__(type(error), error, error.__traceback__)  # marks the span as an error
        raise
    else:
        span.__exit__(None, None, None)


# ---------------------------------------------------------------- messages in Sentry's format

def text_message(role: str, text: str) -> dict:
    return {"role": role, "parts": [{"type": "text", "content": text}]}


def assistant_message(response: ModelResponse) -> dict:
    parts: list[dict] = []
    if response.text:
        parts.append({"type": "text", "content": response.text})
    parts += [{"type": "tool_call", "id": c.id, "name": c.name, "arguments": c.args} for c in response.tool_calls]
    return {"role": "assistant", "parts": parts}


def tool_results_message(results: list[tuple[ToolCall, dict]]) -> dict:
    return {"role": "tool", "parts": [
        {"type": "tool_call_response", "id": call.id, "name": call.name, "response": output}
        for call, output in results
    ]}


# ---------------------------------------------------------------- the three gen_ai spans

@contextmanager
def agent_span(conversation_id: str, attributes: dict) -> Iterator[Any]:
    """One bot turn: a new trace, in the game's Conversation."""
    with sentry_sdk.isolation_scope():
        sentry_sdk.new_trace()
        # Spans read the conversation id from the *current* scope (where this helper puts it).
        sentry_sdk.ai.set_conversation_id(conversation_id)
        with _span(f"invoke_agent {AGENT_NAME}", {
            "sentry.op": "gen_ai.invoke_agent",
            "gen_ai.operation.name": "invoke_agent",
            "gen_ai.agent.name": AGENT_NAME,
            **attributes,
        }, root=True) as span:  # not a child of the websocket span the bot runs inside
            yield span


@contextmanager
def chat_span(model: ChatModel, system: str, messages: list[dict], tools: list[ToolSpec]) -> Iterator[Any]:
    attributes = {
        "sentry.op": "gen_ai.chat",
        "gen_ai.operation.name": "chat",
        "gen_ai.provider.name": model.provider,
        "gen_ai.request.model": model.model,
        "gen_ai.agent.name": AGENT_NAME,
        "gen_ai.system_instructions": system,
        "gen_ai.input.messages": to_json(messages),
    }
    if tools:
        attributes["gen_ai.tool.definitions"] = to_json(
            [{"name": t.name, "description": t.description, "parameters": t.parameters} for t in tools])
    with _span(f"chat {model.model}", attributes) as span:
        yield span


def record_response(span: Any, response: ModelResponse) -> None:
    """Called inside chat_span once the model has answered."""
    span.set_attribute("gen_ai.response.model", response.model)
    span.set_attribute("gen_ai.usage.input_tokens", response.usage.input_tokens)
    span.set_attribute("gen_ai.usage.output_tokens", response.usage.output_tokens)
    span.set_attribute("gen_ai.usage.reasoning.output_tokens", response.usage.reasoning_tokens)
    span.set_attribute("gen_ai.usage.total_tokens", response.usage.total_tokens)
    span.set_attribute("gen_ai.output.messages", to_json([assistant_message(response)]))
    if response.finish_reason:
        span.set_attribute("gen_ai.response.finish_reasons", to_json([response.finish_reason]))
    if response.response_id:
        span.set_attribute("gen_ai.response.id", response.response_id)


@contextmanager
def tool_span(call: ToolCall, spec: ToolSpec | None, context: dict) -> Iterator[Any]:
    """One tool call. `context` holds the game/bot attributes of the current turn."""
    attributes = {
        "sentry.op": "gen_ai.execute_tool",
        "gen_ai.operation.name": "execute_tool",
        "gen_ai.agent.name": AGENT_NAME,
        "gen_ai.tool.name": call.name,
        "gen_ai.tool.call.arguments": to_json(call.args),
    }
    if spec:
        attributes["gen_ai.tool.description"] = spec.description
    if call.id:
        attributes["gen_ai.tool.call.id"] = call.id

    # Same game/bot attributes as the agent span, so tool calls can be filtered alike.
    for key in ("game.id", "game.round", "game.phase", "bot.version"):
        if key in context:
            attributes[key] = context[key]

    with _span(f"execute_tool {call.name}", attributes) as span:
        yield span


@contextmanager
def typing_span(delay_seconds: float) -> Iterator[Any]:
    """The humanizer's deliberate wait, kept separate so it isn't mistaken for model latency."""
    with _span("bot.typing", {"sentry.op": "bot.humanize", "bot.typing_delay_ms": round(delay_seconds * 1000)}) as span:
        yield span


# ---------------------------------------------------------------- end of game: the labels

def emit_game_summary(game: Game, persona: str, turns: list["TurnRecord"]) -> None:
    """One trace per finished game, with one bot.turn_label span per message the bot sent.

    Spans can't be changed after they're sent, and players only say which message
    gave the bot away at the very end. So each label span copies its turn's numbers,
    carries bot.gave_away, and links back to the original invoke_agent span. In
    Explore, group bot.turn_label spans by bot.gave_away to compare the two kinds of turn.
    """
    caught = next((e for e in game.eliminations if e.was_bot), None)
    # Only real people's picks are human labels; scripted players' picks are counted apart.
    real_answers = {pid: mid for pid, mid in game.gave_away.items() if not game.players[pid].is_sim}
    picks = Counter(mid for mid in real_answers.values() if mid)
    sim_picks = Counter(mid for pid, mid in game.gave_away.items() if mid and game.players[pid].is_sim)
    game_attributes = {
        "game.id": game.id,
        "bot.version": game.version,
        "bot.persona": persona,
        "game.winner": game.winner or "none",
        "game.rounds": game.round,
        "game.bot_caught": caught is not None,
        "game.caught_round": caught.round if caught else 0,
        "game.real_humans": sum(1 for p in game.players.values() if not p.is_bot and not p.is_sim),
        "game.sim_players": sum(1 for p in game.players.values() if p.is_sim),
        "game.gave_away_answers": len(real_answers),
        "game.gave_away_guesses": sum(1 for m in real_answers.values() if m is None),
    }
    with sentry_sdk.isolation_scope():
        sentry_sdk.new_trace()
        with _span(f"game_summary {AGENT_NAME}", {"sentry.op": "bot.game_summary", **game_attributes}, root=True):
            for turn in turns:
                if not turn.message_id or not turn.result:
                    continue
                result = turn.result
                with _span("bot.turn_label", {
                    "sentry.op": "bot.turn_label",
                    **game_attributes,
                    "bot.message_id": turn.message_id,
                    "bot.gave_away": picks[turn.message_id] > 0,
                    "bot.gave_away_votes": picks[turn.message_id],
                    "bot.gave_away_sim_votes": sim_picks[turn.message_id],
                    "game.round": turn.round,
                    "game.phase": turn.phase,
                    "bot.trigger": turn.trigger,
                    "bot.suspicion": turn.suspicion,
                    "bot.loop_time_ms": round(result.duration_s * 1000),
                    "bot.typing_delay_ms": turn.typing_delay_ms,
                    "bot.reply_time_ms": round(result.duration_s * 1000) + turn.typing_delay_ms,
                    "bot.steps": result.steps,
                    "bot.tool_call_count": len(result.tool_calls),
                    "bot.tool_calls": to_json(result.tool_calls),
                    "gen_ai.usage.input_tokens": result.usage.input_tokens,
                    "gen_ai.usage.output_tokens": result.usage.output_tokens,
                    "gen_ai.usage.reasoning.output_tokens": result.usage.reasoning_tokens,
                }, links=[{"trace_id": turn.trace_id, "span_id": turn.span_id,
                           "attributes": {"sentry.link.type": "labelled_turn"}}]):
                    pass
