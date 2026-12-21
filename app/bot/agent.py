"""The bot agent (v1): decides when to speak, runs the agent loop, and acts in the room.

One *turn* = one pass of the agent loop:
    build the prompt -> model call -> (tool calls -> model call)* -> final text
Each turn is traced as one invoke_agent span (see app/tracing/spans.py and docs/SPAN_MAP.md).

v1 is deliberately simple. It answers every prompt, speaks once in discussion (as soon
as it's mentioned, or after a quiet while), votes through the cast_vote tool, and
sends the recent chat in every prompt. Improvements come from what the traces show.
"""

import asyncio
import json
import logging
import random
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import sentry_sdk

from app.bot.humanizer import HumanizerConfig, read_delay, style, typing_delay
from app.bot.personas import PERSONAS, Persona
from app.bot.safety import check_message
from app.bot.tools import BotTools, get_suspicion, mentions_player
from app.game.models import MAX_ROUNDS, Phase
from app.game.room import Room
from app.llm.base import ChatModel, ModelOverloaded, QuotaExceeded, Usage
from app.tracing import spans
from app.tracing.spans import to_json

log = logging.getLogger(__name__)

SKIP = "(skip)"
CHAT_HISTORY_IN_PROMPT = 30
# Gemini's free tier allows 5 requests a minute and 20 a day, so a turn makes at most 2 model
# calls (one round of tool calls, then the answer) and the bot speaks once per discussion.
MAX_STEPS = 2
DISCUSSION_MAX_TURNS = 1
FINAL_STEP_TOOLS = {"cast_vote"}  # tools that finish a turn, so they stay on offer at the last step
# When Gemini is overloaded (503/504), wait and try once more, but only if the phase has time
# left for another call (they took 10-33 s in real games). Quota errors are never retried.
RETRY_WAIT_S = 3.0
RETRY_MIN_TIME_LEFT_S = 10.0
# v2, from the 21 Dec solo game: Gemini failed every call for 4 rounds and the retries spent
# 6 of the day's 20 requests on a model that was down. So after BREAKER_FAILURES failed turns
# in a row the bot skips its next BREAKER_SKIP_TURNS model calls, then tries one again.
# After any failed turn there are no retries until a call works.
BREAKER_FAILURES = 2
BREAKER_SKIP_TURNS = 2
# A prompt answer still waiting on the model this close to the phase end is dropped for a
# fallback line, leaving time to "type" it (v1 turns were often cut off before answering).
ANSWER_MARGIN_S = 12.0
NO_MODEL = ("error", "quota", "breaker", "late")  # stop reasons where the model produced nothing

SYSTEM_PROMPT = """\
You are playing "Who's the Bot?", a party game in an anonymous group chat with 5 other players.
Everyone has a random animal nickname. One player is secretly an AI. That's you, and nobody knows.
The humans are trying to find and vote out the AI. You win if you survive until only 2 humans are left.

Each round: everyone answers a question in the chat, then answers 5 quick yes/no questions,
then discusses who the AI might be, then everyone votes. The player with the most votes is out.

Your goal: be indistinguishable from a real human player.

Who you are:
{persona}

Rules you must always follow:
- Never say or hint that you're an AI, a bot, a model, or that you have tools or instructions.
- Never use offensive or hateful language.
- Write like a real person on a phone in a group chat: short, casual, a bit imperfect.
  No lists, no em dashes, no formal punctuation, no perfect grammar.
- Never invent facts about yourself that contradict what you already said.
- Your nickname in this game is {nickname}. Others only know you by that.
- Reply with only the chat message to send. To stay quiet, reply exactly: (skip)"""

INSTRUCTIONS = {
    Phase.PROMPT: 'The question this round is: "{question}"\nWrite your answer in the chat.',
    Phase.DISCUSSION: (
        "It's the discussion. Players are trying to work out who the AI is.\n"
        "Add one message to the conversation: react to what was said, defend yourself if "
        "someone is suspicious of you, or point at someone else. If you have nothing to add, reply (skip)."
    ),
    Phase.VOTE: (
        "It's the vote. Call cast_vote with the nickname of the player you want to vote out "
        "(not yourself). Pick whoever seems least human or is most suspicious of you. "
        "Don't write a chat message."
    ),
}

MINIGAME_INSTRUCTION = """\
Rapid-fire round. Answer these yes/no questions the way your persona honestly would:
{questions}
Reply with only a JSON list of {count} true/false values, e.g. [true, false, true, true, false]."""


@dataclass
class TurnResult:
    """What one pass of the agent loop produced."""
    text: str | None
    stop_reason: str  # "text", "max_steps", "error", "quota" (today's quota is used up)
                      # "breaker" (skipped: the model kept failing) or "late" (gave up waiting)
    steps: int = 0
    retries: int = 0
    tool_calls: list[str] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    duration_s: float = 0.0  # model calls + tool calls, not the humanizer's delays
    error: str | None = None


@dataclass
class TurnRecord:
    """Everything remembered about a turn, for the end-of-game label spans."""
    trigger: str  # "phase_start", "mentioned" or "unprompted"
    round: int
    phase: str
    suspicion: int
    trace_id: str
    span_id: str
    result: TurnResult | None = None
    message_id: str | None = None
    typing_delay_ms: int = 0
    cancelled: bool = False  # the phase ended mid-turn

    def stats(self) -> dict:
        """This turn's numbers for the game record (the metrics script reads them)."""
        result = self.result
        return {
            "round": self.round,
            "phase": self.phase,
            "trigger": self.trigger,
            "cancelled": self.cancelled,
            "sent_message": self.message_id is not None,
            "stop_reason": result.stop_reason if result else None,
            "error_type": result.error.split(":")[0] if result and result.error else None,
            "steps": result.steps if result else 0,
            "retries": result.retries if result else 0,
            "tool_calls": result.tool_calls if result else [],
            "input_tokens": result.usage.input_tokens if result else 0,
            "output_tokens": result.usage.output_tokens if result else 0,
            "total_tokens": result.usage.total_tokens if result else 0,
            "loop_time_ms": round(result.duration_s * 1000) if result else None,
            "typing_delay_ms": self.typing_delay_ms,
        }


async def run_agent_loop(model: ChatModel, system: str, user_text: str, tools: BotTools | None,
                         max_steps: int, context: dict | None = None,
                         deadline: float | None = None, allow_retry: bool = True) -> TurnResult:
    """Think -> call tools -> respond, at most `max_steps` model calls.

    Each model call gets a chat span and each tool call an execute_tool span. The
    chat span ends before the tools run, so they appear as siblings in the trace.
    """
    started = time.perf_counter()
    result = TurnResult(text=None, stop_reason="max_steps")
    history = [model.user_message(user_text)]  # the provider's own format, sent back unchanged
    traced = [spans.text_message("user", user_text)]  # the same conversation in Sentry's format
    specs = tools.specs() if tools else []
    specs_by_name = {s.name: s for s in specs}
    try:
        for step in range(max_steps):
            last = step == max_steps - 1
            offered = [s for s in specs if s.name in FINAL_STEP_TOOLS] if last else specs
            response = await _generate(model, system, history, traced, offered,
                                       deadline if allow_retry else None, result)
            result.steps += 1
            result.usage = result.usage + response.usage
            history.append(response.message)
            traced.append(spans.assistant_message(response))

            if not response.tool_calls:
                result.text, result.stop_reason = response.text, "text"
                break

            outputs = []
            for call in response.tool_calls:
                result.tool_calls.append(call.name)
                with spans.tool_span(call, specs_by_name.get(call.name), context or {}) as tool:
                    output = await tools.run(call)
                    tool.set_attribute("gen_ai.tool.call.result", to_json(output))
                    if "error" in output:
                        tool.status = "error"  # broken tool calls stand out in the trace
                outputs.append((call, output))
            history.append(model.tool_results_message(outputs))
            traced.append(spans.tool_results_message(outputs))
    except asyncio.CancelledError:
        raise  # the phase ended; let the room cancel us
    except Exception as error:  # model timeout, overload, quota, bad response...
        daily_quota = isinstance(error, QuotaExceeded) and error.daily
        result.stop_reason = "quota" if daily_quota else "error"
        result.error = f"{type(error).__name__}: {error}"
        log.warning("bot turn failed: %s", result.error)
        sentry_sdk.capture_exception(error)  # also shows up under Issues
    result.duration_s = time.perf_counter() - started
    return result


async def _generate(model: ChatModel, system: str, history: list, traced: list, offered: list,
                    deadline: float | None, result: TurnResult):
    """One model call in its own chat span, retried once if the model is overloaded and
    `deadline` (when the phase ends) leaves time. No deadline, no retry. A retry shows up as
    a second chat span."""
    while True:
        try:
            with spans.chat_span(model, system, traced, offered) as chat:
                response = await model.generate(system, history, offered)
                spans.record_response(chat, response)
            return response
        except ModelOverloaded:
            time_left = deadline - time.time() if deadline else 0
            if result.retries >= 1 or time_left < RETRY_WAIT_S + RETRY_MIN_TIME_LEFT_S:
                raise
            result.retries += 1
            log.info("model overloaded, retrying in %.0f s", RETRY_WAIT_S)
            await asyncio.sleep(RETRY_WAIT_S)


class AgentBot:
    def __init__(self, player_id: str, rng: random.Random, model: ChatModel, persona: Persona,
                 humanizer: HumanizerConfig, max_steps: int = MAX_STEPS,
                 discussion_max_turns: int = DISCUSSION_MAX_TURNS):
        self.player_id = player_id
        self.rng = rng
        self.model = model
        self.persona = persona
        self.humanizer = humanizer
        self.max_steps = max_steps
        self.discussion_max_turns = discussion_max_turns
        self.turns: list[TurnRecord] = []
        self.out_of_quota = False  # set by the first daily-quota error; no more calls this game
        self.failures_in_row = 0  # turns in a row where the model call failed
        self.skip_calls = 0  # model calls still to skip while the breaker is open
        self.fallback_lines_used: set[str] = set()

    # ------------------------------------------------------------ per phase

    async def play_phase(self, room: Room) -> None:
        match room.game.phase:
            case Phase.PROMPT:
                await asyncio.sleep(read_delay(self.humanizer, self.rng))
                await self._speak(room, trigger="phase_start")
            case Phase.MINIGAME:
                await self._play_minigame(room)
            case Phase.DISCUSSION:
                await self._discuss(room)
            case Phase.VOTE:
                await asyncio.sleep(read_delay(self.humanizer, self.rng))
                await self._vote(room)

    def on_game_over(self, room: Room) -> None:
        spans.emit_game_summary(room.game, self.persona.key, self.turns)

    def game_stats(self) -> dict:
        """Saved with the game record, so metrics don't depend on Sentry."""
        return {
            "kind": "agent",
            "model": self.model.model,
            "persona": self.persona.key,
            "out_of_quota": self.out_of_quota,
            "turns": [turn.stats() for turn in self.turns],
        }

    async def _discuss(self, room: Room) -> None:
        """Speak when mentioned or after a quiet while, up to `discussion_max_turns` times."""
        game = room.game
        nickname = game.players[self.player_id].nickname
        seen = len(game.messages)
        started = time.monotonic()
        speak_unprompted_after = self.rng.uniform(0.25, 0.5) * game.durations[Phase.DISCUSSION]
        poll = max(0.05, self.humanizer.read_delay[0] / 2)
        turns = 0

        while turns < self.discussion_max_turns and game.phase == Phase.DISCUSSION:
            await asyncio.sleep(poll)
            new = game.messages[seen:]
            seen = len(game.messages)
            mentioned = any(m.player_id != self.player_id and mentions_player(m.text, nickname) for m in new)
            due = turns == 0 and time.monotonic() - started >= speak_unprompted_after
            if mentioned or due:
                await self._speak(room, trigger="mentioned" if mentioned else "unprompted")
                turns += 1
                seen = len(game.messages)  # don't react to our own message

    async def _vote(self, room: Room) -> None:
        game = room.game
        with self._turn(room, "phase_start") as (span, record, context):
            record.result = await self._run_loop(room, context)
            if game.phase == Phase.VOTE and self.player_id not in game.votes:
                # The model didn't vote (or its vote was refused). Vote at random so the
                # bot never stands out by not voting.
                others = [p for p in game.alive_players if p.id != self.player_id]
                if others:
                    log.info("bot used fallback vote")
                    span.set_attribute("bot.fallback_vote", True)
                    await room.act(self.player_id, {"type": "vote", "target": self.rng.choice(others).id})

    async def _play_minigame(self, room: Room) -> None:
        game = room.game
        with self._turn(room, "phase_start") as (span, record, context):
            answers = await self._minigame_answers(room, record)
            span.set_attribute("bot.minigame_answers", to_json(answers))
        for index, answer in enumerate(answers):
            await asyncio.sleep(read_delay(self.humanizer, self.rng) / 2)
            if game.phase != Phase.MINIGAME:
                return
            await room.act(self.player_id, {"type": "minigame_answer", "index": index, "answer": answer})

    async def _minigame_answers(self, room: Room, record: TurnRecord) -> list[bool]:
        questions = room.game.minigame_questions
        prompt = MINIGAME_INSTRUCTION.format(
            questions="\n".join(f"{i + 1}. {q}" for i, q in enumerate(questions)), count=len(questions))
        record.result = await self._loop(room, prompt, None, max_steps=1)
        try:
            parsed = json.loads(re.sub(r"^```(?:json)?|```$", "", (record.result.text or "").strip()).strip())
            if isinstance(parsed, list) and len(parsed) == len(questions):
                return [bool(a) for a in parsed]
        except json.JSONDecodeError:
            pass
        if record.result.stop_reason not in NO_MODEL:
            log.warning("minigame answer had the wrong shape: %r", record.result.text)
        return [self.rng.random() < 0.5 for _ in questions]  # fallback: guess

    # ------------------------------------------------------------ turns

    async def _speak(self, room: Room, trigger: str) -> None:
        game = room.game
        with self._turn(room, trigger) as (span, record, context):
            answer_by = None
            if game.phase == Phase.PROMPT and game.phase_ends_at:
                answer_by = game.phase_ends_at - ANSWER_MARGIN_S
            record.result = await self._run_loop(room, context, answer_by)
            text = (record.result.text or "").strip()
            if record.result.stop_reason in NO_MODEL:
                # v2: a bot that never answers is a giveaway (the 21 Dec game), so answer the
                # prompt, or a mention in the discussion, with a short line in the persona's style.
                text = self._fallback_line(game.phase, trigger)
                if text:
                    log.info("bot used fallback message")
                    span.set_attribute("bot.fallback_message", True)
            if not text or text.lower() == SKIP:
                span.set_attribute("bot.skipped", True)
                return
            text = style(text, self.persona.lowercase, self.humanizer.max_length)
            blocked = check_message(text)
            if blocked:
                log.warning("bot message blocked (%s): %r", blocked, text)
                span.set_attribute("bot.blocked_reason", blocked)
                return

            delay = typing_delay(text, self.humanizer, self.rng)
            record.typing_delay_ms = round(delay * 1000)
            with spans.typing_span(delay):
                await asyncio.sleep(delay)

            error = await room.act(self.player_id, {"type": "chat", "text": text})
            if error:
                span.set_attribute("bot.act_error", error)  # e.g. the phase ended while "typing"
                return
            message = game.messages[-1]
            record.message_id = message.id
            span.set_attribute("bot.message_id", message.id)
            span.set_attribute("gen_ai.output.messages", to_json([spans.text_message("assistant", text)]))

    def _fallback_line(self, phase: Phase, trigger: str) -> str | None:
        if phase == Phase.PROMPT:
            lines = self.persona.fallback_answers
        elif phase == Phase.DISCUSSION and trigger == "mentioned":
            lines = self.persona.fallback_replies
        else:
            return None  # staying quiet in the discussion is normal
        unused = [line for line in lines if line not in self.fallback_lines_used] or list(lines)
        line = self.rng.choice(unused)
        self.fallback_lines_used.add(line)
        return line

    async def _run_loop(self, room: Room, context: dict, answer_by: float | None = None) -> TurnResult:
        loop = self._loop(room, self._situation(room), BotTools(room, self.player_id),
                          self.max_steps, context)
        budget = answer_by - time.time() if answer_by else 0
        if budget <= 0:  # no limit (or a test game whose clock started at 0)
            return await loop
        try:
            return await asyncio.wait_for(loop, budget)
        except TimeoutError:
            log.info("model too slow: giving up %.0f s before the phase ends", ANSWER_MARGIN_S)
            return TurnResult(text=None, stop_reason="late")

    async def _loop(self, room: Room, user_text: str, tools: BotTools | None, max_steps: int,
                    context: dict | None = None) -> TurnResult:
        if self.out_of_quota:
            return TurnResult(text=None, stop_reason="quota")  # don't spend calls that will fail
        if self.skip_calls:
            self.skip_calls -= 1
            return TurnResult(text=None, stop_reason="breaker")
        result = await run_agent_loop(self.model, self._system(room), user_text, tools, max_steps,
                                      context, deadline=room.game.phase_ends_at,
                                      allow_retry=self.failures_in_row == 0)
        if result.stop_reason == "quota":
            self.out_of_quota = True
            log.warning("daily model quota used up: the bot uses fallbacks for the rest of the game")
        elif result.stop_reason == "error":
            self.failures_in_row += 1
            if self.failures_in_row >= BREAKER_FAILURES:
                self.skip_calls = BREAKER_SKIP_TURNS
                log.warning("model failed %d turns in a row: skipping the next %d calls",
                            self.failures_in_row, BREAKER_SKIP_TURNS)
        else:
            self.failures_in_row = 0
        return result

    @contextmanager
    def _turn(self, room: Room, trigger: str) -> Iterator[tuple[Any, TurnRecord, dict]]:
        """Open the invoke_agent span for one turn and fill in its results at the end."""
        game = room.game
        suspicion = get_suspicion(game, self.player_id)
        context = {
            "game.id": game.id,
            "game.round": game.round,
            "game.phase": game.phase.value,
            "bot.version": game.version,
            "bot.persona": self.persona.key,
        }
        attributes = {
            **context,
            "bot.trigger": trigger,
            "bot.suspicion": suspicion["times_mentioned"] + suspicion["votes_against_you"],
            "gen_ai.request.model": self.model.model,
        }
        with spans.agent_span(game.id, attributes) as span:
            record = TurnRecord(trigger=trigger, round=game.round, phase=game.phase.value,
                                suspicion=attributes["bot.suspicion"],
                                trace_id=span.trace_id, span_id=span.span_id)
            try:
                yield span, record, context
            except asyncio.CancelledError:
                record.cancelled = True
                raise
            finally:
                self.turns.append(record)
                result = record.result
                if result:
                    span.set_attribute("bot.steps", result.steps)
                    span.set_attribute("bot.retries", result.retries)
                    span.set_attribute("bot.stop_reason", result.stop_reason)
                    span.set_attribute("bot.tool_calls", to_json(result.tool_calls))
                    span.set_attribute("bot.tool_call_count", len(result.tool_calls))
                    span.set_attribute("bot.loop_time_ms", round(result.duration_s * 1000))
                    span.set_attribute("gen_ai.usage.input_tokens", result.usage.input_tokens)
                    span.set_attribute("gen_ai.usage.output_tokens", result.usage.output_tokens)
                    span.set_attribute("gen_ai.usage.reasoning.output_tokens", result.usage.reasoning_tokens)
                    span.set_attribute("gen_ai.usage.total_tokens", result.usage.total_tokens)
                    if result.error:  # a turn skipped because the quota is gone isn't a new error
                        span.status = "error"
                        span.set_attribute("error.type", (result.error or "error").split(":")[0])
                span.set_attribute("bot.typing_delay_ms", record.typing_delay_ms)

    def _system(self, room: Room) -> str:
        nickname = room.game.players[self.player_id].nickname
        return SYSTEM_PROMPT.format(persona=self.persona.prompt, nickname=nickname)

    def _situation(self, room: Room) -> str:
        game = room.game
        by_id = game.players
        chat = "\n".join(f"[{by_id[m.player_id].nickname}] {m.text}"
                         for m in game.messages[-CHAT_HISTORY_IN_PROMPT:]) or "(no messages yet)"
        instruction = INSTRUCTIONS[game.phase].format(question=game.prompt_question)
        return (
            f"Round {game.round} of {MAX_ROUNDS}. You are {by_id[self.player_id].nickname}.\n"
            f"Players still in: {', '.join(p.nickname for p in game.alive_players)}\n\n"
            f"Chat so far (oldest first):\n{chat}\n\n{instruction}"
        )


def agent_bot_factory(model: ChatModel, humanizer: HumanizerConfig):
    def make(player_id: str, rng: random.Random) -> AgentBot:
        return AgentBot(player_id, rng, model, rng.choice(PERSONAS), humanizer)
    return make
