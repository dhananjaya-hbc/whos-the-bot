"""Scripted "human" players for the bench: rules and line pools, no AI.

A SimPlayer joins a room the way a browser does. The room pushes it the same state a
browser gets (from engine.view_for, which hides the bot), and it acts only through
room.act. So it can't know who the bot is: it guesses from what it can see, like a person.

How it guesses (suspicion_scores): answering the prompt late or not at all, writing
polished text (capitals, full stops, long messages), and being accused by others.
"""

import asyncio
import random
import time
from dataclasses import dataclass

from app.game.room import Room
from sim import lines


@dataclass(frozen=True)
class Personality:
    key: str
    chattiness: float  # chance of chatting in a discussion, and of replying when named
    accuses: float  # chance a discussion message is an accusation
    caps: bool  # writes with capitals and full stops
    speed: tuple[float, float]  # when they act, as a fraction of the time left in the phase
    noise: float  # how random their suspicion is
    follows_crowd: bool  # votes for whoever the chat accuses most


PERSONALITIES = [
    Personality("quiet", chattiness=0.3, accuses=0.3, caps=False, speed=(0.3, 0.7), noise=1.0, follows_crowd=False),
    Personality("chatty", chattiness=0.95, accuses=0.4, caps=False, speed=(0.05, 0.3), noise=0.8, follows_crowd=False),
    Personality("detective", chattiness=0.8, accuses=0.8, caps=True, speed=(0.15, 0.45), noise=0.4, follows_crowd=False),
    Personality("joker", chattiness=0.7, accuses=0.2, caps=False, speed=(0.1, 0.5), noise=1.5, follows_crowd=False),
    Personality("follower", chattiness=0.5, accuses=0.3, caps=False, speed=(0.2, 0.6), noise=0.6, follows_crowd=True),
]


def polish(text: str) -> float:
    """How "written" a message looks. People in a group chat rarely bother."""
    text = text.strip()
    if not text:
        return 0.0
    return 0.5 * (text[0].isupper() + (text[-1] in ".!?") + (len(text) > 60))


def mentions(view: dict, player: dict) -> int:
    """How many times others named `player` in this round's discussion."""
    name = player["nickname"].lower()
    return sum(1 for m in view["messages"]
               if m["round"] == view["round"] and m["phase"] == "discussion"
               and m["player_id"] != player["id"] and name in m["text"].lower())


def suspicion_scores(view: dict, rng: random.Random, noise: float) -> dict[str, float]:
    """A score per other living player, from what this player can see. Higher = more bot-like."""
    others = [p for p in view["players"] if p["alive"] and p["id"] != view["you"]]
    this_round = [m for m in view["messages"] if m["round"] == view["round"]]
    answer_order = [m["player_id"] for m in sorted(this_round, key=lambda m: m["sent_at"]) if m["phase"] == "prompt"]
    answered = list(dict.fromkeys(answer_order))  # first answer per player, in order

    scores = {}
    for player in others:
        if player["id"] in answered:
            lateness = answered.index(player["id"]) / max(1, len(answered) - 1)
        else:
            lateness = 1.5  # didn't answer at all
        written = sum(polish(m["text"]) for m in this_round if m["player_id"] == player["id"])
        scores[player["id"]] = lateness + written + 0.5 * mentions(view, player) + rng.gauss(0, noise)
    return scores


class SimPlayer:
    """One scripted player. Pass it to room.connect as its connection."""

    def __init__(self, room: Room, player_id: str, personality: Personality, rng: random.Random):
        self.room = room
        self.player_id = player_id
        self.personality = personality
        self.rng = rng
        self.view: dict | None = None
        self._phase_key: tuple | None = None
        self._tasks: list[asyncio.Task] = []
        self._replied_this_phase = False
        self._seen_messages = 0

    async def send_json(self, data: dict) -> None:
        """Called by the room with every update, exactly like a browser's WebSocket."""
        if data.get("type") != "state":
            return
        self.view = data["state"]
        key = (self.view["round"], self.view["phase"])
        if key != self._phase_key:
            self._phase_key = key
            for task in self._tasks:
                if task is not asyncio.current_task():  # never cancel ourselves mid-broadcast
                    task.cancel()
            self._replied_this_phase = False
            self._seen_messages = len(self.view["messages"])
            self._tasks = [self._start(self._play(key), key)]
        elif self.view["phase"] == "discussion":
            self._maybe_answer_accusation()

    # ------------------------------------------------------------ phases

    async def _play(self, key: tuple) -> None:
        view = self.view
        phase = view["phase"]
        alive = view["you_alive"]
        if phase == "prompt" and alive:
            await self._wait()
            await self._say(self._answer(view["prompt_question"]))
        elif phase == "minigame" and alive and view["my_minigame_answers"]:
            for index in range(len(view["my_minigame_answers"])):
                await self._wait(scale=0.15)
                await self._act({"type": "minigame_answer", "index": index, "answer": self.rng.random() < 0.5})
        elif phase == "discussion" and alive:
            if self.rng.random() < self.personality.chattiness:
                await self._wait()
                await self._say(self._discussion_line())
        elif phase == "vote" and alive:
            await self._wait()
            target = self._pick_vote()
            if target:
                await self._act({"type": "vote", "target": target})
        elif phase == "gave_away" and self.view["bot_messages"] is not None:
            await self._wait()
            await self._act({"type": "gave_away", "message_id": self._pick_gave_away()})

    def _start(self, coroutine, key: tuple) -> asyncio.Task:
        task = asyncio.create_task(coroutine)
        task.phase_key = key  # which phase this task acts for
        return task

    def _maybe_answer_accusation(self) -> None:
        new = self.view["messages"][self._seen_messages:]
        self._seen_messages = len(self.view["messages"])
        me = self._me()
        named = any(m["player_id"] != self.player_id and me["nickname"].lower() in m["text"].lower() for m in new)
        if named and self.view["you_alive"] and not self._replied_this_phase \
                and self.rng.random() < self.personality.chattiness:
            self._replied_this_phase = True
            self._tasks.append(self._start(self._reply_later(self.rng.choice(lines.DEFENSES)), self._phase_key))

    async def _reply_later(self, text: str) -> None:
        await self._wait(scale=0.3)
        await self._say(text)

    # ------------------------------------------------------------ choices

    def _answer(self, question: str) -> str:
        used = {m["text"].lower() for m in self.view["messages"]}
        pool = [a for a in lines.ANSWERS.get(question, lines.GENERIC_ANSWERS) if a not in used]
        return self.rng.choice(pool or lines.GENERIC_ANSWERS)

    def _discussion_line(self) -> str:
        scores = suspicion_scores(self.view, self.rng, self.personality.noise)
        if scores and self.rng.random() < self.personality.accuses:
            suspect = self._nickname(max(scores, key=scores.get))
            accused = self._most_accused()
            if accused and self.rng.random() < 0.5:
                return self.rng.choice(lines.AGREEMENTS).format(name=self._nickname(accused))
            return self.rng.choice(lines.ACCUSATIONS).format(name=suspect)
        return self.rng.choice(lines.REACTIONS)

    def _pick_vote(self) -> str | None:
        if self.personality.follows_crowd:
            accused = self._most_accused()
            if accused:
                return accused
        scores = suspicion_scores(self.view, self.rng, self.personality.noise)
        return max(scores, key=scores.get) if scores else None

    def _pick_gave_away(self) -> str | None:
        messages = self.view["bot_messages"]
        if not messages or self.rng.random() < 0.2:
            return None  # "honestly, just a guess"
        return max(messages, key=lambda m: polish(m["text"]) + self.rng.random())["id"]

    def _most_accused(self) -> str | None:
        counts = {p["id"]: mentions(self.view, p) for p in self.view["players"]
                  if p["alive"] and p["id"] != self.player_id}
        best = max(counts, key=counts.get, default=None)
        return best if best and counts[best] > 0 else None

    # ------------------------------------------------------------ helpers

    async def _wait(self, scale: float = 1.0) -> None:
        """Sleep for a share of the time left in the phase, by this personality's speed."""
        ends_at = self.view.get("phase_ends_at")
        left = max(0.0, ends_at - time.time()) if ends_at else 5.0
        await asyncio.sleep(left * self.rng.uniform(*self.personality.speed) * scale)

    async def _say(self, text: str) -> None:
        if self.personality.caps:
            text = text[0].upper() + text[1:]
            text = text if text[-1] in ".!?😂😭" else text + "."
        await self._act({"type": "chat", "text": text})

    async def _act(self, action: dict) -> None:
        key = self._key_of_current_task()
        if key is not None and key != self._phase_key:
            return  # this task belongs to a phase that has ended
        await self.room.act(self.player_id, action)

    def _key_of_current_task(self) -> tuple | None:
        task = asyncio.current_task()
        return getattr(task, "phase_key", None)

    def _me(self) -> dict:
        return next(p for p in self.view["players"] if p["id"] == self.player_id)

    def _nickname(self, player_id: str) -> str:
        return next(p["nickname"] for p in self.view["players"] if p["id"] == player_id)


async def seat_sim_players(room: Room, count: int, rng: random.Random) -> list[SimPlayer]:
    """Join `count` scripted players to a room in the lobby, one of each personality in turn."""
    players = []
    for i in range(count):
        player_id = room.join()
        room.game.players[player_id].is_sim = True
        player = SimPlayer(room, player_id, PERSONALITIES[i % len(PERSONALITIES)], random.Random(rng.random()))
        await room.connect(player_id, player)
        players.append(player)
    return players
