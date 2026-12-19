"""The scripted bench players: their guesses, and a whole game against the dummy bot."""

import asyncio
import json
import random

from app.bot.dummy import dummy_bot_factory
from app.game.content import PROMPT_QUESTIONS
from app.game.models import Phase
from app.game.room import RoomManager
from sim import lines
from sim.players import polish, seat_sim_players, suspicion_scores


def test_every_prompt_question_has_its_own_answers():
    assert set(PROMPT_QUESTIONS) <= set(lines.ANSWERS)


def test_polished_text_looks_more_written():
    assert polish("I would say Pilawoos, honestly.") > polish("pilawoos lol")


def message(player_id, text, sent_at, phase="prompt"):
    return {"id": f"m{sent_at}", "player_id": player_id, "text": text, "round": 1, "phase": phase,
            "sent_at": sent_at}


def view_with(messages):
    players = [{"id": pid, "nickname": name, "alive": True}
               for pid, name in [("me", "Red Fox"), ("a", "Blue Owl"), ("b", "Pink Cat"), ("c", "Gold Ant")]]
    return {"you": "me", "round": 1, "players": players, "messages": messages}


def test_late_polished_answer_is_the_most_suspicious():
    view = view_with([message("a", "galle lol", 1), message("b", "idk", 2),
                      message("c", "Definitely Pilawoos, it is the best place in Colombo.", 3)])
    scores = suspicion_scores(view, random.Random(0), noise=0)
    assert max(scores, key=scores.get) == "c"
    assert "me" not in scores


def test_saying_nothing_is_suspicious_too():
    view = view_with([message("a", "galle lol", 1), message("b", "idk", 2)])
    scores = suspicion_scores(view, random.Random(0), noise=0)
    assert max(scores, key=scores.get) == "c"


def test_a_whole_game_runs_with_five_sim_players(tmp_path):
    async def play():
        manager = RoomManager(dummy_bot_factory(delay_range=(0, 0.01)), "v1", "bench", min_humans=5,
                              data_dir=str(tmp_path), phase_time_scale=0.01)
        room = manager.create_room()
        players = await seat_sim_players(room, 5, random.Random(7))
        await room.act(players[0].player_id, {"type": "start"})
        await asyncio.wait_for(room.finished.wait(), timeout=20)
        return room

    room = asyncio.run(play())
    game = room.game
    assert game.phase == Phase.GAME_OVER and game.winner in ("humans", "bot")
    first_answers = {m.player_id for m in game.messages if m.round == 1 and m.phase == Phase.PROMPT}
    humans = {p.id for p in game.players.values() if not p.is_bot}
    assert humans <= first_answers  # every sim player answered the first prompt
    assert any(e.votes for e in game.eliminations)  # and they voted
    record = json.loads((tmp_path / "games.jsonl").read_text())
    assert record["environment"] == "bench"


def test_sim_players_are_marked_but_browsers_cannot_see_it():
    from app.game import engine

    async def seat():
        manager = RoomManager(dummy_bot_factory(), "v1", "solo", min_humans=5, data_dir="unused")
        room = manager.create_room()
        real_person = room.join()
        await seat_sim_players(room, 4, random.Random(1))
        return room, real_person

    room, real_person = asyncio.run(seat())
    assert sum(p.is_sim for p in room.game.players.values()) == 4
    assert not room.game.players[real_person].is_sim
    view = engine.view_for(room.game, real_person)
    assert all("is_sim" not in p for p in view["players"])


def test_bench_runner_plays_and_saves_games(tmp_path):
    from sim.run import make_manager, run_bench, summarize

    manager = make_manager("dummy", 0.01, str(tmp_path), "v1")
    results = asyncio.run(run_bench(manager, games=2, timeout=30))

    assert len(results) == 2
    assert all(r.winner in ("humans", "bot") and r.rounds >= 1 for r in results)
    records = [json.loads(line) for line in (tmp_path / "games.jsonl").read_text().splitlines()]
    assert [r["environment"] for r in records] == ["bench", "bench"]
    assert records[0]["real_humans"] == 0 and records[0]["sim_players"] == 5
    assert records[0]["bot"]["kind"] == "dummy"  # the room saved the bot's stats
    assert "games played:   2" in summarize(results)
