import random

from app.bot.tools import get_suspicion, mentions_player
from app.game import engine
from app.game.models import Phase


def started_game():
    rng = random.Random(4)
    game = engine.create_game("TEST", "v1", "dev", min_humans=3)
    for _ in range(3):
        engine.add_human(game)
    bot = engine.start_game(game, now=0, rng=rng)
    humans = [p for p in game.alive_players if not p.is_bot]
    return game, bot, humans, rng


def test_mentions_match_full_nickname_or_animal_but_not_inside_words():
    assert mentions_player("Blue Fox is sus", "Blue Fox")
    assert mentions_player("i think FOX", "Blue Fox")
    assert not mentions_player("foxes are cute", "Blue Fox")


def test_no_suspicion_at_the_start():
    game, bot, _, _ = started_game()
    assert get_suspicion(game, bot.id) == {"times_mentioned": 0, "votes_against_you": 0, "recent_mentions": []}


def test_counts_mentions_by_others_but_not_the_bots_own_messages():
    game, bot, humans, _ = started_game()
    animal = bot.nickname.split()[-1]
    engine.post_message(game, humans[0].id, f"{bot.nickname} is quiet", now=1)
    engine.post_message(game, humans[1].id, f"yeah the {animal.lower()} is sus", now=2)
    engine.post_message(game, bot.id, f"why me, i'm {bot.nickname}", now=3)
    engine.post_message(game, humans[2].id, "anyway", now=4)

    suspicion = get_suspicion(game, bot.id)
    assert suspicion["times_mentioned"] == 2
    assert suspicion["recent_mentions"][-1] == {"from": humans[1].nickname, "text": f"yeah the {animal.lower()} is sus"}


def test_recent_mentions_keeps_only_the_last_three():
    game, bot, humans, _ = started_game()
    for i in range(5):
        engine.post_message(game, humans[0].id, f"{bot.nickname} #{i}", now=i)
    suspicion = get_suspicion(game, bot.id)
    assert suspicion["times_mentioned"] == 5
    assert [m["text"] for m in suspicion["recent_mentions"]] == [f"{bot.nickname} #{i}" for i in (2, 3, 4)]


def test_counts_votes_against_the_bot_from_past_rounds():
    game, bot, humans, rng = started_game()
    while game.phase != Phase.VOTE:
        engine.advance(game, now=0, rng=rng)
    engine.cast_vote(game, humans[0].id, bot.id)
    engine.cast_vote(game, humans[1].id, humans[2].id)
    engine.cast_vote(game, humans[2].id, humans[1].id)
    engine.advance(game, now=0, rng=rng)  # tie: nobody out, but the vote is recorded
    assert get_suspicion(game, bot.id)["votes_against_you"] == 1
