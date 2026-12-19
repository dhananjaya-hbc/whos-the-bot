import json
import random

from app.game import engine
from app.game.models import Phase
from app.storage import save_game


def finished_game_with_bot_caught():
    rng = random.Random(3)
    game = engine.create_game("ABCD", "v0", "dev", min_humans=3)
    for _ in range(3):
        engine.add_human(game)
    bot = engine.start_game(game, now=100, rng=rng)
    bot_msg = engine.post_message(game, bot.id, "lol same", now=101)
    while game.phase != Phase.VOTE:
        engine.advance(game, now=102, rng=rng)
    humans = [p for p in game.alive_players if not p.is_bot]
    for human in humans:
        engine.cast_vote(game, human.id, bot.id)
    engine.advance(game, now=103, rng=rng)  # -> RESULT
    engine.advance(game, now=104, rng=rng)  # -> GAVE_AWAY
    engine.submit_gave_away(game, humans[0].id, bot_msg.id)
    engine.submit_gave_away(game, humans[1].id, None)
    engine.advance(game, now=105, rng=rng)  # -> GAME_OVER
    return game, bot, bot_msg


def test_save_game_appends_one_json_line_per_game(tmp_path):
    game, bot, bot_msg = finished_game_with_bot_caught()
    path = save_game(game, tmp_path)
    save_game(game, tmp_path)

    lines = path.read_text().splitlines()
    assert len(lines) == 2
    record = json.loads(lines[0])
    assert record["game_id"] == game.id
    assert record["winner"] == "humans"
    assert record["bot_caught"] is True and record["caught_round"] == 1
    assert record["bot_player_id"] == bot.id
    assert {"player_id": record["gave_away"][0]["player_id"], "by_sim": False, "message_id": bot_msg.id,
            "message_text": "lol same"} in record["gave_away"]
    assert any(label["message_id"] is None for label in record["gave_away"])
    assert record["bot"] is None  # no bot stats given


def test_record_keeps_the_bot_stats_it_is_given(tmp_path):
    game, bot, bot_msg = finished_game_with_bot_caught()
    stats = {"kind": "agent", "model": "fake-1", "persona": "galle", "out_of_quota": False, "turns": []}
    record = json.loads(save_game(game, tmp_path, bot_stats=stats).read_text())
    assert record["bot"] == stats


def test_record_keeps_every_rounds_prompt_and_minigame_answers(tmp_path):
    rng = random.Random(5)
    game = engine.create_game("ABCD", "v0", "dev", min_humans=3)
    for _ in range(4):
        engine.add_human(game)
    engine.start_game(game, now=100, rng=rng)
    for round_number in (1, 2):
        engine.advance(game, now=101, rng=rng)  # PROMPT -> MINIGAME
        player = game.alive_players[0]
        engine.answer_minigame(game, player.id, 0, round_number == 1)
        engine.advance(game, now=102, rng=rng)  # MINIGAME -> DISCUSSION
        while game.phase != Phase.PROMPT:  # nobody votes: tie, next round
            engine.advance(game, now=103, rng=rng)

    record = json.loads(save_game(game, tmp_path).read_text())
    rounds = record["minigames"]
    assert [r["round"] for r in rounds] == [1, 2]
    assert rounds[0]["answers"][player.id][0] is True
    assert rounds[1]["answers"][player.id][0] is False
    assert len(rounds[0]["questions"]) == len(rounds[0]["answers"][player.id])
    assert record["prompts"] == game.asked_prompts and len(record["prompts"]) == 3


def test_record_tells_real_people_from_scripted_players(tmp_path):
    game, bot, bot_msg = finished_game_with_bot_caught()
    real, sim = list(game.gave_away)  # the two players who answered "gave it away"
    third = next(p for p in game.players.values() if not p.is_bot and p.id not in (real, sim))
    game.players[sim].is_sim = third.is_sim = True  # one real person, two scripted players

    record = json.loads(save_game(game, tmp_path).read_text())
    assert (record["real_humans"], record["sim_players"]) == (1, 2)
    by_player = {label["player_id"]: label["by_sim"] for label in record["gave_away"]}
    assert by_player == {real: False, sim: True}
    assert sum(p["is_sim"] for p in record["players"]) == 2
