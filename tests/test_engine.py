import random

import pytest

from app.game import engine
from app.game.engine import InvalidAction
from app.game.models import MAX_ROUNDS, Phase


def started_game(humans: int = 5, seed: int = 1):
    """A game with `humans` humans plus the bot, already in round 1's prompt phase."""
    rng = random.Random(seed)
    game = engine.create_game("ABCD", "v0", "dev", min_humans=humans)
    for _ in range(humans):
        engine.add_human(game)
    bot = engine.start_game(game, now=0, rng=rng)
    return game, bot, rng


def humans_of(game):
    return [p for p in game.alive_players if not p.is_bot]


def go_to(game, rng, phase):
    while game.phase != phase:
        engine.advance(game, now=0, rng=rng)


def vote_out(game, rng, target_id):
    """Every alive player (except the target) votes for target; the target votes for someone else."""
    go_to(game, rng, Phase.VOTE)
    for player in game.alive_players:
        if player.id == target_id:
            other = next(p for p in game.alive_players if p.id != target_id)
            engine.cast_vote(game, player.id, other.id)
        else:
            engine.cast_vote(game, player.id, target_id)
    engine.advance(game, now=0, rng=rng)  # -> RESULT


# ---------------------------------------------------------------- lobby and start

def test_cannot_start_without_enough_players():
    game = engine.create_game("ABCD", "v0", "dev", min_humans=5)
    engine.add_human(game)
    with pytest.raises(InvalidAction):
        engine.start_game(game, now=0, rng=random.Random(1))


def test_room_holds_five_humans():
    game = engine.create_game("ABCD", "v0", "dev")
    for _ in range(5):
        engine.add_human(game)
    with pytest.raises(InvalidAction):
        engine.add_human(game)


def test_start_adds_one_bot_and_unique_names():
    game, bot, _ = started_game()
    assert len(game.seat_order) == 6
    assert sum(p.is_bot for p in game.players.values()) == 1
    assert len({p.nickname for p in game.players.values()}) == 6
    assert bot.nickname and bot.avatar
    assert game.phase == Phase.PROMPT and game.round == 1
    assert game.phase_ends_at == game.durations[Phase.PROMPT]


def test_bot_seat_is_not_always_the_same():
    seats = set()
    for seed in range(20):
        game, bot, _ = started_game(seed=seed)
        seats.add(game.seat_order.index(bot.id))
    assert len(seats) > 1


# ---------------------------------------------------------------- phases

def test_round_goes_through_phases_in_order():
    game, _, rng = started_game()
    seen = [game.phase]
    for _ in range(4):
        engine.advance(game, now=0, rng=rng)
        seen.append(game.phase)
    assert seen == [Phase.PROMPT, Phase.MINIGAME, Phase.DISCUSSION, Phase.VOTE, Phase.RESULT]


def test_chat_only_in_prompt_and_discussion():
    game, _, rng = started_game()
    human = humans_of(game)[0]
    engine.post_message(game, human.id, "hi", now=1)
    engine.advance(game, now=0, rng=rng)  # -> MINIGAME
    with pytest.raises(InvalidAction):
        engine.post_message(game, human.id, "hi again", now=2)


def test_empty_messages_are_rejected_and_long_ones_trimmed():
    game, _, _ = started_game()
    human = humans_of(game)[0]
    with pytest.raises(InvalidAction):
        engine.post_message(game, human.id, "   ", now=1)
    message = engine.post_message(game, human.id, "x" * 500, now=1)
    assert len(message.text) == engine.MAX_MESSAGE_LENGTH


def test_minigame_answers_once_each():
    game, _, rng = started_game()
    go_to(game, rng, Phase.MINIGAME)
    human = humans_of(game)[0]
    engine.answer_minigame(game, human.id, 0, True)
    with pytest.raises(InvalidAction):
        engine.answer_minigame(game, human.id, 0, False)
    assert game.minigame_answers[human.id][0] is True


# ---------------------------------------------------------------- voting

def test_vote_rules():
    game, _, rng = started_game()
    a, b = humans_of(game)[:2]
    with pytest.raises(InvalidAction):
        engine.cast_vote(game, a.id, b.id)  # not the vote phase yet
    go_to(game, rng, Phase.VOTE)
    with pytest.raises(InvalidAction):
        engine.cast_vote(game, a.id, a.id)  # yourself
    engine.cast_vote(game, a.id, b.id)
    with pytest.raises(InvalidAction):
        engine.cast_vote(game, a.id, b.id)  # twice


def test_human_voted_out_and_game_continues():
    game, _, rng = started_game()
    victim = humans_of(game)[0]
    vote_out(game, rng, victim.id)
    assert not victim.alive and victim.eliminated_round == 1
    assert game.winner is None
    engine.advance(game, now=0, rng=rng)
    assert game.phase == Phase.PROMPT and game.round == 2


def test_eliminated_player_cannot_chat_or_vote():
    game, _, rng = started_game()
    victim = humans_of(game)[0]
    vote_out(game, rng, victim.id)
    engine.advance(game, now=0, rng=rng)  # round 2 prompt
    with pytest.raises(InvalidAction):
        engine.post_message(game, victim.id, "I'm back", now=1)


def test_tie_eliminates_nobody():
    game, _, rng = started_game()
    a, b = humans_of(game)[:2]
    go_to(game, rng, Phase.VOTE)
    engine.cast_vote(game, a.id, b.id)
    engine.cast_vote(game, b.id, a.id)
    engine.advance(game, now=0, rng=rng)
    assert all(p.alive for p in game.players.values())
    assert game.eliminations[-1].player_id is None


# ---------------------------------------------------------------- endings

def test_catching_the_bot_leads_to_gave_away_then_game_over():
    game, bot, rng = started_game()
    bot_msg = engine.post_message(game, bot.id, "lol same", now=1)
    vote_out(game, rng, bot.id)
    assert game.winner == "humans"
    engine.advance(game, now=0, rng=rng)
    assert game.phase == Phase.GAVE_AWAY

    humans = [p for p in game.players.values() if not p.is_bot]
    engine.submit_gave_away(game, humans[0].id, bot_msg.id)
    for human in humans[1:]:
        engine.submit_gave_away(game, human.id, None)
    assert engine.everyone_done(game)
    assert game.gave_away[humans[0].id] == bot_msg.id

    engine.advance(game, now=99, rng=rng)
    assert game.phase == Phase.GAME_OVER and game.ended_at == 99


def test_gave_away_only_accepts_bot_messages():
    game, bot, rng = started_game()
    human = humans_of(game)[0]
    human_msg = engine.post_message(game, human.id, "hello", now=1)
    vote_out(game, rng, bot.id)
    engine.advance(game, now=0, rng=rng)
    with pytest.raises(InvalidAction):
        engine.submit_gave_away(game, human.id, human_msg.id)


def test_bot_wins_when_two_humans_remain():
    game, _, rng = started_game(humans=3)
    vote_out(game, rng, humans_of(game)[0].id)
    assert game.winner == "bot"
    engine.advance(game, now=0, rng=rng)
    assert game.phase == Phase.GAME_OVER


def test_bot_wins_if_it_survives_the_round_limit():
    game, _, rng = started_game()
    for _ in range(MAX_ROUNDS):
        go_to(game, rng, Phase.VOTE)
        engine.advance(game, now=0, rng=rng)  # nobody votes: a "tie"
        if game.winner:
            break
        engine.advance(game, now=0, rng=rng)
    assert game.winner == "bot" and game.round == MAX_ROUNDS


# ---------------------------------------------------------------- privacy of the view

def test_view_hides_the_bot_and_other_votes_until_game_over():
    game, bot, rng = started_game()
    a, b = humans_of(game)[:2]
    go_to(game, rng, Phase.VOTE)
    engine.cast_vote(game, a.id, b.id)

    view = engine.view_for(game, b.id)
    assert all("is_bot" not in p for p in view["players"])
    assert view["my_vote"] is None and view["votes_cast"] == 1
    assert bot.id not in str(view["bot_messages"])

    game.phase = Phase.GAME_OVER
    revealed = engine.view_for(game, b.id)
    assert [p["id"] for p in revealed["players"] if p["is_bot"]] == [bot.id]
