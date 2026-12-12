"""FastAPI app: serves the page, creates rooms, and runs one WebSocket per player.

Run:  uvicorn app.main:app --reload
"""

from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.bot.dummy import dummy_bot_factory
from app.config import load_settings
from app.game.engine import InvalidAction
from app.game.room import RoomManager

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

# WebSocket close codes 4000-4999 are free for apps to define.
CLOSE_ROOM_NOT_FOUND = 4404
CLOSE_CANNOT_JOIN = 4409

settings = load_settings()
bot_delay = (3 * settings.phase_time_scale, 10 * settings.phase_time_scale)
rooms = RoomManager(
    bot_factory=dummy_bot_factory(bot_delay),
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
