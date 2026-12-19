"""A placeholder bot with fixed lines, so the game can be played before the AI exists.

It acts only through `room.act`, the same path a human's browser uses.
"""

import asyncio
import random
from typing import TYPE_CHECKING

from app.game.models import Phase

if TYPE_CHECKING:
    from app.game.room import Room

PROMPT_LINES = ["hmm good one", "honestly not sure", "the one near my place tbh", "same as everyone lol"]
DISCUSSION_LINES = ["idk who it is yet", "someone's being very quiet", "not me guys 😅", "hmm"]


class DummyBot:
    def __init__(self, player_id: str, rng: random.Random, delay_range: tuple[float, float] = (3, 10)):
        self.player_id = player_id
        self.rng = rng
        self.delay_range = delay_range

    async def play_phase(self, room: "Room") -> None:
        game = room.game
        await self._pause()

        match game.phase:
            case Phase.PROMPT:
                await room.act(self.player_id, {"type": "chat", "text": self.rng.choice(PROMPT_LINES)})
            case Phase.DISCUSSION:
                await room.act(self.player_id, {"type": "chat", "text": self.rng.choice(DISCUSSION_LINES)})
            case Phase.MINIGAME:
                for index in range(len(game.minigame_questions)):
                    await room.act(self.player_id, {"type": "minigame_answer", "index": index,
                                                    "answer": self.rng.random() < 0.5})
            case Phase.VOTE:
                others = [p for p in game.alive_players if p.id != self.player_id]
                if others:
                    target = self.rng.choice(others)
                    await room.act(self.player_id, {"type": "vote", "target": target.id})

    def game_stats(self) -> dict:
        return {"kind": "dummy", "model": None, "persona": None, "out_of_quota": False, "turns": []}

    async def _pause(self) -> None:
        await asyncio.sleep(self.rng.uniform(*self.delay_range))


def dummy_bot_factory(delay_range: tuple[float, float] = (3, 10)):
    def make(player_id: str, rng: random.Random) -> DummyBot:
        return DummyBot(player_id, rng, delay_range)
    return make
