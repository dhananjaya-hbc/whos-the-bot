"""Room tests run real asyncio timers with very short phases.

pytest can't await by itself without a plugin, so each test calls asyncio.run().
"""

import asyncio
import json
import random

from app.bot.dummy import dummy_bot_factory
from app.game.engine import create_game
from app.game.models import DEFAULT_DURATIONS, Phase
from app.game.room import Room, RoomManager

FAST = {phase: 0.02 for phase in DEFAULT_DURATIONS}


class FakeConnection:
    def __init__(self):
        self.sent: list[dict] = []

    async def send_json(self, data: dict) -> None:
        self.sent.append(data)

    def last_state(self) -> dict:
        return next(m["state"] for m in reversed(self.sent) if m["type"] == "state")


def make_room(tmp_path, humans: int = 2) -> Room:
    game = create_game("TEST", "v0", "dev", min_humans=humans, durations=FAST)
    return Room(game, random.Random(7), dummy_bot_factory(delay_range=(0, 0.005)), str(tmp_path))


def test_full_game_runs_on_timers_and_is_saved(tmp_path):
    async def scenario():
        room = make_room(tmp_path)
        alice, bob = room.join(), room.join()
        alice_conn, bob_conn = FakeConnection(), FakeConnection()
        await room.connect(alice, alice_conn)
        await room.connect(bob, bob_conn)

        await room.act(alice, {"type": "start"})
        await asyncio.wait_for(room.finished.wait(), timeout=5)
        return room, alice_conn

    room, alice_conn = asyncio.run(scenario())

    assert room.game.phase == Phase.GAME_OVER
    assert alice_conn.last_state()["phase"] == "game_over"
    # With two humans who never vote, the bot's single vote knocks one out, or
    # nobody votes until the round limit. Either way the bot wins.
    assert room.game.winner == "bot"
    record = json.loads((tmp_path / "games.jsonl").read_text().splitlines()[0])
    assert record["game_id"] == room.game.id and record["winner"] == "bot"


def test_invalid_action_sends_error_only_to_that_player(tmp_path):
    async def scenario():
        room = make_room(tmp_path)
        alice, bob = room.join(), room.join()
        alice_conn, bob_conn = FakeConnection(), FakeConnection()
        await room.connect(alice, alice_conn)
        await room.connect(bob, bob_conn)
        await room.act(alice, {"type": "vote", "target": bob})  # lobby: voting not open
        return alice_conn, bob_conn

    alice_conn, bob_conn = asyncio.run(scenario())
    assert alice_conn.sent[-1] == {"type": "error", "message": "Voting isn't open."}
    assert all(m["type"] != "error" for m in bob_conn.sent)


def test_everyone_voting_ends_the_phase_early(tmp_path):
    async def scenario():
        game = create_game("TEST", "v0", "dev", min_humans=2,
                           durations={phase: 60 for phase in DEFAULT_DURATIONS})
        room = Room(game, random.Random(7), dummy_bot_factory(delay_range=(0, 0)), str(tmp_path))
        alice, bob = room.join(), room.join()
        await room.act(alice, {"type": "start"})
        for _ in range(3):  # prompt -> minigame -> discussion -> vote, without waiting 60 s
            room._advance()
        await asyncio.sleep(0.01)  # let the bot cast its vote
        await room.act(alice, {"type": "vote", "target": bob})
        await room.act(bob, {"type": "vote", "target": alice})
        return room.game.phase  # asyncio.run cancels the leftover timer task on exit

    assert asyncio.run(scenario()) == Phase.RESULT


def test_room_codes_are_unique_and_case_insensitive(tmp_path):
    async def scenario():
        manager = RoomManager(dummy_bot_factory(), "v0", "dev", 2, str(tmp_path))
        codes = {manager.create_room().game.code for _ in range(50)}
        first = next(iter(codes))
        return codes, manager.get(first.lower())

    codes, found = asyncio.run(scenario())
    assert len(codes) == 50 and found is not None
