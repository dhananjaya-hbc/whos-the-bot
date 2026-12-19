"""Game data: players, chat messages, and the state of one game.

These are plain data containers. The rules that change them live in engine.py.
"""

from dataclasses import dataclass, field
from enum import Enum


class Phase(str, Enum):
    LOBBY = "lobby"
    PROMPT = "prompt"
    MINIGAME = "minigame"
    DISCUSSION = "discussion"
    VOTE = "vote"
    RESULT = "result"
    GAVE_AWAY = "gave_away"
    GAME_OVER = "game_over"


# Seconds each timed phase lasts. Tests and the bench pass shorter ones.
DEFAULT_DURATIONS: dict[Phase, float] = {
    Phase.PROMPT: 60,
    Phase.MINIGAME: 60,
    Phase.DISCUSSION: 45,
    Phase.VOTE: 15,
    Phase.RESULT: 8,
    Phase.GAVE_AWAY: 30,
}

SEATS = 6
HUMAN_SEATS = SEATS - 1
MAX_ROUNDS = 6  # stops endless tie games; the bot wins if it survives this long


@dataclass
class Player:
    id: str
    nickname: str = ""  # assigned at game start, the same way for humans and the bot
    avatar: str = ""
    is_bot: bool = False
    is_sim: bool = False  # a scripted bench player (sim/players.py), never shown to browsers
    alive: bool = True
    eliminated_round: int | None = None


@dataclass
class ChatMessage:
    id: str
    player_id: str
    text: str
    round: int
    phase: Phase
    sent_at: float  # unix seconds


@dataclass
class Elimination:
    round: int
    player_id: str | None  # None when the vote was a tie
    was_bot: bool
    votes: dict[str, str]  # voter id -> target id, kept for analysis


@dataclass
class Game:
    id: str
    code: str  # short join code shown to players
    version: str  # bot version, e.g. "v1"
    environment: str  # "live", "bench" or "dev"
    min_humans: int = HUMAN_SEATS
    durations: dict[Phase, float] = field(default_factory=lambda: dict(DEFAULT_DURATIONS))

    players: dict[str, Player] = field(default_factory=dict)
    seat_order: list[str] = field(default_factory=list)  # player ids, shuffled at start

    phase: Phase = Phase.LOBBY
    round: int = 0
    phase_ends_at: float | None = None

    messages: list[ChatMessage] = field(default_factory=list)
    prompt_question: str = ""
    asked_prompts: list[str] = field(default_factory=list)  # so no question repeats in a game
    minigame_questions: list[str] = field(default_factory=list)
    minigame_answers: dict[str, list[bool | None]] = field(default_factory=dict)
    minigame_history: list[dict] = field(default_factory=list)  # every round's questions and answers, kept for analysis
    votes: dict[str, str] = field(default_factory=dict)  # this round only: voter -> target

    eliminations: list[Elimination] = field(default_factory=list)
    winner: str | None = None  # "humans" or "bot"
    gave_away: dict[str, str | None] = field(default_factory=dict)  # human id -> bot message id, None = "just a guess"

    started_at: float | None = None
    ended_at: float | None = None

    @property
    def bot(self) -> Player | None:
        return next((p for p in self.players.values() if p.is_bot), None)

    @property
    def alive_players(self) -> list[Player]:
        return [self.players[pid] for pid in self.seat_order if self.players[pid].alive]

    @property
    def alive_humans(self) -> list[Player]:
        return [p for p in self.alive_players if not p.is_bot]
