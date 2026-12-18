"""The game's rules as a state machine.

Every function here is plain synchronous Python: it checks that an action is
allowed in the current phase, then changes the Game. There are no timers or
network code, so the rules can be tested directly. The caller passes in `now`
(unix seconds) and a random generator, which keeps the tests deterministic.

room.py owns the timers and calls `advance()` when a phase's time is up.
"""

import random
import uuid
from itertools import product

from app.game.content import ANIMALS, COLOURS, MINIGAME_QUESTION_COUNT, MINIGAME_QUESTIONS, PROMPT_QUESTIONS
from app.game.models import (
    HUMAN_SEATS,
    MAX_ROUNDS,
    ChatMessage,
    Elimination,
    Game,
    Phase,
    Player,
)
from app.game.votes import tally_votes

MAX_MESSAGE_LENGTH = 200
CHAT_PHASES = {Phase.PROMPT, Phase.DISCUSSION}
HUMANS_LEFT_FOR_BOT_WIN = 2


class InvalidAction(Exception):
    """A player tried something the rules don't allow right now."""


def new_id() -> str:
    return uuid.uuid4().hex[:8]


# ---------------------------------------------------------------- lobby

def create_game(code: str, version: str, environment: str, min_humans: int = HUMAN_SEATS,
                durations: dict[Phase, float] | None = None) -> Game:
    game = Game(id=new_id(), code=code, version=version, environment=environment, min_humans=min_humans)
    if durations:
        game.durations.update(durations)
    return game


def add_human(game: Game) -> Player:
    if game.phase != Phase.LOBBY:
        raise InvalidAction("The game has already started.")
    if len(game.players) >= HUMAN_SEATS:
        raise InvalidAction("The room is full.")
    player = Player(id=new_id())
    game.players[player.id] = player
    return player


def start_game(game: Game, now: float, rng: random.Random) -> Player:
    """Add the bot, shuffle seats, hand out names, and begin round 1. Returns the bot."""
    if game.phase != Phase.LOBBY:
        raise InvalidAction("The game has already started.")
    if len(game.players) < game.min_humans:
        raise InvalidAction(f"Need at least {game.min_humans} players to start.")

    bot = Player(id=new_id(), is_bot=True)
    game.players[bot.id] = bot

    # The bot's seat is random, so its position never gives it away.
    game.seat_order = list(game.players)
    rng.shuffle(game.seat_order)

    # Every name is drawn the same way, so the bot's name can't stand out either.
    identities = rng.sample(list(product(COLOURS, ANIMALS)), len(game.seat_order))
    for player_id, (colour, animal) in zip(game.seat_order, identities):
        game.players[player_id].nickname = f"{colour} {animal}"
        game.players[player_id].avatar = ANIMALS[animal]

    game.started_at = now
    _start_round(game, now, rng)
    return bot


# ---------------------------------------------------------------- player actions

def post_message(game: Game, player_id: str, text: str, now: float) -> ChatMessage:
    player = _alive_player(game, player_id)
    if game.phase not in CHAT_PHASES:
        raise InvalidAction("Chat is closed right now.")
    text = text.strip()[:MAX_MESSAGE_LENGTH]
    if not text:
        raise InvalidAction("Message is empty.")
    message = ChatMessage(id=new_id(), player_id=player.id, text=text,
                          round=game.round, phase=game.phase, sent_at=now)
    game.messages.append(message)
    return message


def answer_minigame(game: Game, player_id: str, index: int, answer: bool) -> None:
    _alive_player(game, player_id)
    if game.phase != Phase.MINIGAME:
        raise InvalidAction("The mini-game isn't running.")
    if not 0 <= index < len(game.minigame_questions):
        raise InvalidAction("No such question.")
    answers = game.minigame_answers[player_id]
    if answers[index] is not None:
        raise InvalidAction("Already answered.")
    answers[index] = answer


def cast_vote(game: Game, voter_id: str, target_id: str) -> None:
    _alive_player(game, voter_id)
    if game.phase != Phase.VOTE:
        raise InvalidAction("Voting isn't open.")
    if voter_id in game.votes:
        raise InvalidAction("You've already voted.")
    if voter_id == target_id:
        raise InvalidAction("You can't vote for yourself.")
    target = game.players.get(target_id)
    if target is None or not target.alive:
        raise InvalidAction("That player isn't in the game.")
    game.votes[voter_id] = target_id


def submit_gave_away(game: Game, player_id: str, message_id: str | None) -> None:
    """A human picks the bot message that gave it away, or None for 'just a guess'."""
    player = game.players.get(player_id)
    if player is None or player.is_bot:
        raise InvalidAction("Only human players answer this.")
    if game.phase != Phase.GAVE_AWAY:
        raise InvalidAction("Not accepting answers now.")
    if player_id in game.gave_away:
        raise InvalidAction("Already answered.")
    if message_id is not None and message_id not in {m.id for m in _bot_messages(game)}:
        raise InvalidAction("Pick one of the bot's messages.")
    game.gave_away[player_id] = message_id


# ---------------------------------------------------------------- timers

def advance(game: Game, now: float, rng: random.Random) -> None:
    """Move to the next phase. Called when the current phase's time is up."""
    match game.phase:
        case Phase.PROMPT:
            _enter(game, Phase.MINIGAME, now)
            game.minigame_questions = rng.sample(MINIGAME_QUESTIONS, MINIGAME_QUESTION_COUNT)
            game.minigame_answers = {p.id: [None] * MINIGAME_QUESTION_COUNT for p in game.alive_players}
        case Phase.MINIGAME:
            # The answers are cleared next round, so keep a copy for the game record.
            game.minigame_history.append({
                "round": game.round,
                "questions": list(game.minigame_questions),
                "answers": {pid: list(answers) for pid, answers in game.minigame_answers.items()},
            })
            _enter(game, Phase.DISCUSSION, now)
        case Phase.DISCUSSION:
            game.votes = {}
            _enter(game, Phase.VOTE, now)
        case Phase.VOTE:
            _resolve_vote(game)
            _enter(game, Phase.RESULT, now)
        case Phase.RESULT:
            if game.winner == "humans":
                _enter(game, Phase.GAVE_AWAY, now)
            elif game.winner == "bot":
                _finish(game, now)
            else:
                _start_round(game, now, rng)
        case Phase.GAVE_AWAY:
            _finish(game, now)
        case _:
            raise InvalidAction(f"Nothing comes after {game.phase.value}.")


def everyone_done(game: Game) -> bool:
    """True when nobody has anything left to do, so the timer can end early."""
    match game.phase:
        case Phase.MINIGAME:
            return all(None not in answers for answers in game.minigame_answers.values())
        case Phase.VOTE:
            return all(p.id in game.votes for p in game.alive_players)
        case Phase.GAVE_AWAY:
            return all(p.id in game.gave_away for p in game.players.values() if not p.is_bot)
        case _:
            return False


# ---------------------------------------------------------------- what each player may see

def view_for(game: Game, viewer_id: str) -> dict:
    """The game as one player is allowed to see it. Hides the bot and other people's votes.

    The browser only ever gets this, never the Game itself.
    """
    over = game.phase == Phase.GAME_OVER
    viewer = game.players.get(viewer_id)
    reveal_minigame = game.phase in {Phase.DISCUSSION, Phase.VOTE, Phase.RESULT}

    view = {
        "code": game.code,
        "phase": game.phase.value,
        "round": game.round,
        "max_rounds": MAX_ROUNDS,
        "phase_ends_at": game.phase_ends_at,
        "you": viewer.id if viewer else None,
        "you_alive": viewer.alive if viewer else False,
        "players": [_public_player(p, show_bot=over) for p in _seated_players(game)],
        "humans_joined": sum(1 for p in game.players.values() if not p.is_bot),
        "min_humans": game.min_humans,
        "messages": [_public_message(m) for m in game.messages],
        "prompt_question": game.prompt_question,
        "minigame_questions": game.minigame_questions if game.phase != Phase.PROMPT else [],
        "my_minigame_answers": game.minigame_answers.get(viewer_id),
        "minigame_reveal": game.minigame_answers if reveal_minigame else None,
        "my_vote": game.votes.get(viewer_id),
        "votes_cast": len(game.votes),
        "last_result": None,
        "winner": game.winner if game.phase in {Phase.RESULT, Phase.GAVE_AWAY, Phase.GAME_OVER} else None,
        "bot_messages": None,
        "my_gave_away_done": viewer_id in game.gave_away,
    }
    if game.phase in {Phase.RESULT, Phase.GAVE_AWAY, Phase.GAME_OVER} and game.eliminations:
        last = game.eliminations[-1]
        view["last_result"] = {"round": last.round, "player_id": last.player_id, "was_bot": last.was_bot}
    if game.phase == Phase.GAVE_AWAY or over:
        view["bot_messages"] = [_public_message(m) for m in _bot_messages(game)]
    return view


# ---------------------------------------------------------------- helpers

def _start_round(game: Game, now: float, rng: random.Random) -> None:
    game.round += 1
    game.votes = {}
    game.minigame_questions = []
    game.minigame_answers = {}
    unused = [q for q in PROMPT_QUESTIONS if q not in game.asked_prompts]
    game.prompt_question = rng.choice(unused)
    game.asked_prompts.append(game.prompt_question)
    _enter(game, Phase.PROMPT, now)


def _resolve_vote(game: Game) -> None:
    target_id = tally_votes(game.votes)
    target = game.players.get(target_id) if target_id else None
    game.eliminations.append(Elimination(
        round=game.round,
        player_id=target_id,
        was_bot=bool(target and target.is_bot),
        votes=dict(game.votes),
    ))
    if target:
        target.alive = False
        target.eliminated_round = game.round

    if target and target.is_bot:
        game.winner = "humans"
    elif len(game.alive_humans) <= HUMANS_LEFT_FOR_BOT_WIN or game.round >= MAX_ROUNDS:
        game.winner = "bot"


def _enter(game: Game, phase: Phase, now: float) -> None:
    game.phase = phase
    duration = game.durations.get(phase)
    game.phase_ends_at = now + duration if duration is not None else None


def _finish(game: Game, now: float) -> None:
    game.phase = Phase.GAME_OVER
    game.phase_ends_at = None
    game.ended_at = now


def _alive_player(game: Game, player_id: str) -> Player:
    player = game.players.get(player_id)
    if player is None:
        raise InvalidAction("You're not in this game.")
    if not player.alive:
        raise InvalidAction("You've been eliminated.")
    return player


def _bot_messages(game: Game) -> list[ChatMessage]:
    bot = game.bot
    return [m for m in game.messages if bot and m.player_id == bot.id]


def _seated_players(game: Game) -> list[Player]:
    # Before the game starts there's no seat order yet, and the bot hasn't joined.
    return [game.players[pid] for pid in game.seat_order] if game.seat_order else list(game.players.values())


def _public_player(player: Player, show_bot: bool) -> dict:
    data = {"id": player.id, "nickname": player.nickname, "avatar": player.avatar,
            "alive": player.alive, "eliminated_round": player.eliminated_round}
    if show_bot:
        data["is_bot"] = player.is_bot
    return data


def _public_message(message: ChatMessage) -> dict:
    return {"id": message.id, "player_id": message.player_id, "text": message.text,
            "round": message.round, "phase": message.phase.value, "sent_at": message.sent_at}
