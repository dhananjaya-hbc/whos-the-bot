"""FastAPI app: serves the page, creates rooms, and runs one WebSocket per player.

Run:  uvicorn app.main:app --reload
"""

import logging
import random
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.bot.agent import agent_bot_factory
from app.bot.dummy import dummy_bot_factory
from app.bot.humanizer import HumanizerConfig
from app.config import load_settings
from app.game.engine import InvalidAction
from app.game.room import RoomManager
from app.llm.gemini import GeminiModel
from app.tracing.setup import init_sentry
from sim.players import seat_sim_players

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

# WebSocket close codes 4000-4999 are free for apps to define.
CLOSE_ROOM_NOT_FOUND = 4404
CLOSE_CANNOT_JOIN = 4409

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

settings = load_settings()
init_sentry(settings.sentry_dsn, settings.app_env, settings.bot_version)


def make_bot_factory():
    if settings.bot_kind == "dummy":
        scale = settings.phase_time_scale
        return dummy_bot_factory((3 * scale, 10 * scale))
    if not settings.gemini_api_key:
        raise RuntimeError("BOT_KIND=agent needs GEMINI_API_KEY in .env (or set BOT_KIND=dummy).")
    model = GeminiModel(settings.gemini_api_key, settings.gemini_model)
    return agent_bot_factory(model, HumanizerConfig().scaled(settings.phase_time_scale))


rooms = RoomManager(
    bot_factory=make_bot_factory(),
    version=settings.bot_version,
    environment=settings.app_env,
    min_humans=settings.min_humans,
    data_dir=settings.data_dir,
    phase_time_scale=settings.phase_time_scale,
)

app = FastAPI(title="Who's the Bot?")
app.mount("/static", StaticFiles(directory=STATIC_DIR, check_dir=False), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/rooms")
async def create_room() -> dict:
    room = rooms.create_room()
    if settings.sim_players:
        await seat_sim_players(room, settings.sim_players, random.Random())
    return {"code": room.game.code}


@app.websocket("/ws/{code}")
async def play(websocket: WebSocket, code: str, player_id: str | None = None) -> None:
    await websocket.accept()
    room = rooms.get(code)
    if room is None:
        await websocket.close(CLOSE_ROOM_NOT_FOUND, "No room with that code.")
        return

    # A returning player (page refresh) sends their id back and keeps their seat.
    if player_id not in room.game.players or room.game.players[player_id].is_bot:
        try:
            player_id = room.join()
        except InvalidAction as error:
            await websocket.close(CLOSE_CANNOT_JOIN, str(error))
            return

    await websocket.send_json({"type": "welcome", "player_id": player_id})
    await room.connect(player_id, websocket)
    try:
        while True:
            message = await websocket.receive_json()
            await room.act(player_id, message)
    except (WebSocketDisconnect, ValueError):
        # ValueError: the browser sent something that isn't JSON.
        room.disconnect(player_id)
