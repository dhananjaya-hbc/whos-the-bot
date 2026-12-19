"""Rooms: the async layer around the game engine.

A Room holds one Game, the players' connections, the phase timer and the bot.
Humans (through the WebSocket) and the bot both act through `Room.act`, so the
server treats the bot exactly like any other player.

asyncio only switches between tasks at an `await`. The engine functions never
await, so each action runs start to finish without another one cutting in.
"""

import asyncio
import logging
import random
import string
import time
from typing import Awaitable, Callable, Protocol

from app.game import engine
from app.game.engine import InvalidAction
from app.game.models import DEFAULT_DURATIONS, Game, Phase
from app.storage import save_game

log = logging.getLogger(__name__)

JOIN_CODE_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"  # no I or O: they look like 1 and 0
JOIN_CODE_LENGTH = 4


class Connection(Protocol):
    async def send_json(self, data: dict) -> None: ...


class BotPlayer(Protocol):
    """Anything that can play a phase for the bot's seat."""

    async def play_phase(self, room: "Room") -> None: ...


BotFactory = Callable[[str, random.Random], BotPlayer]  # (bot player id, rng) -> bot


class Room:
    def __init__(self, game: Game, rng: random.Random, bot_factory: BotFactory,
                 data_dir: str, phase_time_scale: float = 1.0,
                 on_finished: Callable[["Room"], Awaitable[None] | None] | None = None):
        self.game = game
        self.rng = rng
        self.bot_factory = bot_factory
        self.bot: BotPlayer | None = None
        self.data_dir = data_dir
        self.phase_time_scale = phase_time_scale
        self.on_finished = on_finished
        self.connections: dict[str, Connection] = {}
        self._timer: asyncio.Task | None = None
        self._bot_task: asyncio.Task | None = None
        self.finished = asyncio.Event()

    # ------------------------------------------------------------ connections

    def join(self) -> str:
        return engine.add_human(self.game).id

    async def connect(self, player_id: str, connection: Connection) -> None:
        self.connections[player_id] = connection
        await self.broadcast()

    def disconnect(self, player_id: str) -> None:
        self.connections.pop(player_id, None)

    # ------------------------------------------------------------ actions

    async def act(self, player_id: str, message: dict) -> str | None:
        """Apply one action from a player (human or bot), then update everyone.

        Returns the error message if the action was refused, otherwise None.
        """
        try:
            self._apply(player_id, message)
        except InvalidAction as error:
            await self._send(player_id, {"type": "error", "message": str(error)})
            return str(error)
        except (KeyError, TypeError, ValueError):
            await self._send(player_id, {"type": "error", "message": "Malformed message."})
            return "Malformed message."

        if engine.everyone_done(self.game):
            self._advance()  # no need to wait out the timer
        await self.broadcast()
        return None

    def _apply(self, player_id: str, message: dict) -> None:
        now = time.time()
        match message["type"]:
            case "start":
                bot = engine.start_game(self.game, now, self.rng)
                self.bot = self.bot_factory(bot.id, self.rng)
                self._on_phase_change()
            case "chat":
                engine.post_message(self.game, player_id, str(message["text"]), now)
            case "minigame_answer":
                engine.answer_minigame(self.game, player_id, int(message["index"]), bool(message["answer"]))
            case "vote":
                engine.cast_vote(self.game, player_id, str(message["target"]))
            case "gave_away":
                engine.submit_gave_away(self.game, player_id, message.get("message_id"))
            case other:
                raise InvalidAction(f"Unknown action: {other}")

    # ------------------------------------------------------------ phases and timers

    def _advance(self) -> None:
        engine.advance(self.game, time.time(), self.rng)
        self._on_phase_change()

    def _on_phase_change(self) -> None:
        """Restart the timer and the bot for the new phase."""
        for task in (self._timer, self._bot_task):
            if task and task is not asyncio.current_task():
                task.cancel()
        self._timer = self._bot_task = None

        if self.game.phase == Phase.GAME_OVER:
            asyncio.create_task(self._finish())
            return
        if self.game.phase_ends_at is not None:
            self._timer = asyncio.create_task(self._run_timer(self.game.phase, self.game.round))
        if self.bot and self.game.bot and self.game.bot.alive:
            self._bot_task = asyncio.create_task(self._run_bot())

    async def _run_timer(self, phase: Phase, round_number: int) -> None:
        await asyncio.sleep(max(0.0, self.game.phase_ends_at - time.time()))
        # Guard against a stale timer: if the phase already moved on, do nothing.
        if self.game.phase == phase and self.game.round == round_number:
            self._advance()
            await self.broadcast()

    async def _run_bot(self) -> None:
        try:
            await self.bot.play_phase(self)
        except asyncio.CancelledError:
            raise
        except Exception:
            # A broken bot must never crash the game for the humans.
            log.exception("bot failed during %s", self.game.phase.value)

    async def _finish(self) -> None:
        game_stats = getattr(self.bot, "game_stats", None)
        bot_stats = None
        if game_stats:
            try:
                bot_stats = game_stats()
            except Exception:
                log.exception("bot game_stats failed")  # still save the game itself
        save_game(self.game, self.data_dir, self.phase_time_scale, bot_stats)
        on_game_over = getattr(self.bot, "on_game_over", None)
        if on_game_over:
            try:
                on_game_over(self)  # e.g. the agent sends its end-of-game label spans
            except Exception:
                log.exception("bot on_game_over failed")
        self.finished.set()
        if self.on_finished:
            result = self.on_finished(self)
            if asyncio.iscoroutine(result):
                await result

    # ------------------------------------------------------------ sending

    async def broadcast(self) -> None:
        server_time = time.time()  # lets the browser correct for its own clock being off
        for player_id in list(self.connections):
            view = engine.view_for(self.game, player_id)
            await self._send(player_id, {"type": "state", "state": view, "server_time": server_time})

    async def _send(self, player_id: str, data: dict) -> None:
        connection = self.connections.get(player_id)
        if connection is None:
            return
        try:
            await connection.send_json(data)
        except Exception:
            self.disconnect(player_id)  # the browser went away; they can reconnect


class RoomManager:
    def __init__(self, bot_factory: BotFactory, version: str, environment: str, min_humans: int,
                 data_dir: str, phase_time_scale: float = 1.0):
        self.bot_factory = bot_factory
        self.version = version
        self.environment = environment
        self.min_humans = min_humans
        self.data_dir = data_dir
        self.phase_time_scale = phase_time_scale
        self.rooms: dict[str, Room] = {}

    def create_room(self) -> Room:
        code = self._new_code()
        durations = {phase: seconds * self.phase_time_scale for phase, seconds in DEFAULT_DURATIONS.items()}
        game = engine.create_game(code, self.version, self.environment, self.min_humans, durations)
        room = Room(game, random.Random(), self.bot_factory, self.data_dir, self.phase_time_scale)
        self.rooms[code] = room
        return room

    def get(self, code: str) -> Room | None:
        return self.rooms.get(code.upper())

    def _new_code(self) -> str:
        while True:
            code = "".join(random.choices(JOIN_CODE_LETTERS, k=JOIN_CODE_LENGTH))
            if code not in self.rooms:
                return code
