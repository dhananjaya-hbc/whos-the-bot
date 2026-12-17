"""The bot agent (v1): decides when to speak, runs the agent loop, and acts in the room.

One *turn* = one pass of the agent loop:
    build the prompt -> model call -> (tool calls -> model call)* -> final text
A turn is what Phase 3 traces as one invoke_agent span.

v1 is deliberately simple. It answers every prompt, speaks in discussion when
mentioned (or once if nobody mentions it), votes through the cast_vote tool, and
sends the recent chat in every prompt. Improvements come from what the traces show.
"""

import asyncio
import json
import logging
import random
import re
import time
from dataclasses import dataclass, field

from app.bot.humanizer import HumanizerConfig, read_delay, style, typing_delay
from app.bot.personas import PERSONAS, Persona
from app.bot.safety import check_message
from app.bot.tools import BotTools, mentions_player
from app.game.models import MAX_ROUNDS, Phase
from app.game.room import Room
from app.llm.base import ChatModel, Usage

log = logging.getLogger(__name__)

AGENT_NAME = "Who's the Bot"
SKIP = "(skip)"
CHAT_HISTORY_IN_PROMPT = 30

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
    text: str | None
    stop_reason: str  # "text", "max_steps" or "error"
    steps: int = 0
    tool_calls: list[str] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    duration_s: float = 0.0
    error: str | None = None


async def run_agent_loop(model: ChatModel, system: str, user_text: str, tools: BotTools,
                         max_steps: int) -> TurnResult:
    """Think -> call tools -> respond, at most `max_steps` model calls."""
    started = time.perf_counter()
    result = TurnResult(text=None, stop_reason="max_steps")
    history = [model.user_message(user_text)]
    try:
        for _ in range(max_steps):
            response = await model.generate(system, history, tools.specs())
            result.steps += 1
            result.usage = result.usage + response.usage
            history.append(response.message)  # sent back unchanged (Gemini needs this)

            if not response.tool_calls:
                result.text, result.stop_reason = response.text, "text"
                break

            outputs = []
            for call in response.tool_calls:
                result.tool_calls.append(call.name)
                outputs.append((call, await tools.run(call)))
            history.append(model.tool_results_message(outputs))
    except asyncio.CancelledError:
        raise  # the phase ended; let the room cancel us
    except Exception as error:  # model timeout, overload, bad response...
        result.stop_reason, result.error = "error", f"{type(error).__name__}: {error}"
        log.warning("bot turn failed: %s", result.error)
    result.duration_s = time.perf_counter() - started
    return result


class AgentBot:
    def __init__(self, player_id: str, rng: random.Random, model: ChatModel, persona: Persona,
                 humanizer: HumanizerConfig, max_steps: int = 4, discussion_max_turns: int = 3):
        self.player_id = player_id
        self.rng = rng
        self.model = model
        self.persona = persona
        self.humanizer = humanizer
        self.max_steps = max_steps
        self.discussion_max_turns = discussion_max_turns
        self.turns: list[TurnResult] = []  # kept for tests and, later, metrics

    # ------------------------------------------------------------ per phase

    async def play_phase(self, room: Room) -> None:
        match room.game.phase:
            case Phase.PROMPT:
                await asyncio.sleep(read_delay(self.humanizer, self.rng))
                await self._speak(room)
            case Phase.MINIGAME:
                await self._play_minigame(room)
            case Phase.DISCUSSION:
                await self._discuss(room)
            case Phase.VOTE:
                await asyncio.sleep(read_delay(self.humanizer, self.rng))
                await self._vote(room)

    async def _discuss(self, room: Room) -> None:
        """Speak when mentioned; otherwise speak once after a quiet while."""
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
                await self._speak(room)
                turns += 1
                seen = len(game.messages)  # don't react to our own message

    async def _vote(self, room: Room) -> None:
        await self.take_turn(room)
        game = room.game
        if game.phase == Phase.VOTE and self.player_id not in game.votes:
            # The model didn't vote (or its vote was refused). Vote at random so the
            # bot never stands out by not voting.
            others = [p for p in game.alive_players if p.id != self.player_id]
            if others:
                log.info("bot used fallback vote")
                await room.act(self.player_id, {"type": "vote", "target": self.rng.choice(others).id})

    async def _play_minigame(self, room: Room) -> None:
        game = room.game
        answers = await self._minigame_answers(room)
        for index, answer in enumerate(answers):
            await asyncio.sleep(read_delay(self.humanizer, self.rng) / 2)
            if game.phase != Phase.MINIGAME:
                return
            await room.act(self.player_id, {"type": "minigame_answer", "index": index, "answer": answer})

    async def _minigame_answers(self, room: Room) -> list[bool]:
        questions = room.game.minigame_questions
        prompt = MINIGAME_INSTRUCTION.format(
            questions="\n".join(f"{i + 1}. {q}" for i, q in enumerate(questions)), count=len(questions))
        history = [self.model.user_message(prompt)]
        try:
            response = await self.model.generate(self._system(room), history, [])
            parsed = json.loads(re.sub(r"^```(?:json)?|```$", "", response.text.strip()).strip())
            if isinstance(parsed, list) and len(parsed) == len(questions):
                return [bool(a) for a in parsed]
            log.warning("minigame answer had the wrong shape: %r", response.text)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.warning("minigame answers failed: %s", error)
        return [self.rng.random() < 0.5 for _ in questions]  # fallback: guess

    # ------------------------------------------------------------ turns

    async def _speak(self, room: Room) -> None:
        result = await self.take_turn(room)
        text = (result.text or "").strip()
        if not text or text.lower() == SKIP:
            return
        text = style(text, self.persona.lowercase, self.humanizer.max_length)
        blocked = check_message(text)
        if blocked:
            log.warning("bot message blocked (%s): %r", blocked, text)
            return
        await asyncio.sleep(typing_delay(text, self.humanizer, self.rng))
        await room.act(self.player_id, {"type": "chat", "text": text})

    async def take_turn(self, room: Room) -> TurnResult:
        tools = BotTools(room, self.player_id)
        result = await run_agent_loop(self.model, self._system(room), self._situation(room), tools, self.max_steps)
        self.turns.append(result)
        return result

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
