"""Saves finished games as one JSON line each in data/games.jsonl.

JSONL (one JSON object per line) is easy to append to and easy to read back
line by line in the metrics script.
"""

import json
from pathlib import Path

from app.game.models import Game

GAMES_FILE = "games.jsonl"


def game_record(game: Game, phase_time_scale: float = 1.0, bot_stats: dict | None = None) -> dict:
    bot = game.bot
    caught = next((e for e in game.eliminations if e.was_bot), None)
    messages_by_id = {m.id: m for m in game.messages}
    return {
        "game_id": game.id,
        "version": game.version,
        "environment": game.environment,
        "min_humans": game.min_humans,
        "phase_time_scale": phase_time_scale,
        "started_at": game.started_at,
        "ended_at": game.ended_at,
        "rounds": game.round,
        "winner": game.winner,
        "bot_caught": caught is not None,
        "caught_round": caught.round if caught else None,
        "bot_player_id": bot.id if bot else None,
        # Which bot played ("agent" or "dummy"), whether the daily quota ran out, and each
        # turn's steps, tokens and timings. None for games saved before this was added.
        "bot": bot_stats,
        "real_humans": sum(1 for p in game.players.values() if not p.is_bot and not p.is_sim),
        "sim_players": sum(1 for p in game.players.values() if p.is_sim),
        "players": [
            {"id": p.id, "nickname": p.nickname, "is_bot": p.is_bot, "is_sim": p.is_sim,
             "eliminated_round": p.eliminated_round}
            for p in (game.players[pid] for pid in game.seat_order)
        ],
        "prompts": game.asked_prompts,
        "minigames": game.minigame_history,
        "eliminations": [
            {"round": e.round, "player_id": e.player_id, "was_bot": e.was_bot, "votes": e.votes}
            for e in game.eliminations
        ],
        "gave_away": [
            {
                "player_id": player_id,
                "by_sim": game.players[player_id].is_sim,
                "message_id": message_id,
                "message_text": messages_by_id[message_id].text if message_id else None,
            }
            for player_id, message_id in game.gave_away.items()
        ],
        "messages": [
            {"id": m.id, "player_id": m.player_id, "text": m.text, "round": m.round,
             "phase": m.phase.value, "sent_at": m.sent_at}
            for m in game.messages
        ],
    }


def save_game(game: Game, data_dir: str | Path, phase_time_scale: float = 1.0,
              bot_stats: dict | None = None) -> Path:
    path = Path(data_dir) / GAMES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(game_record(game, phase_time_scale, bot_stats), ensure_ascii=False) + "\n")
    return path
