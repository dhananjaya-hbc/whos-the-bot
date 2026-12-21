"""Bench runner: play whole games with scripted players in every human seat, no browser.

    python -m sim.run --games 20                # dummy bot: free, about a second a game
    python -m sim.run --games 1 --bot agent     # real Gemini bot: uses daily quota (15-25 requests a game)

Games are saved with environment "bench" to data/bench/ (not data/), so they never mix
with the solo games played by a real person.
"""

import argparse
import asyncio
import random
import statistics
from dataclasses import dataclass

from app.bot.dummy import dummy_bot_factory
from app.game.models import HUMAN_SEATS, Game
from app.game.room import RoomManager
from sim.players import seat_sim_players

ENVIRONMENT = "bench"
DEFAULT_DATA_DIR = "data/bench"


@dataclass
class GameResult:
    winner: str | None
    rounds: int
    ties: int
    bot_caught: bool

    @classmethod
    def of(cls, game: Game) -> "GameResult":
        return cls(
            winner=game.winner,
            rounds=game.round,
            ties=sum(e.player_id is None for e in game.eliminations),
            bot_caught=any(e.was_bot for e in game.eliminations),
        )


async def play_one(manager: RoomManager, seed: int, timeout: float) -> GameResult:
    """One game: seat scripted players in every human seat, start, wait for the end."""
    room = manager.create_room()
    room.rng.seed(seed)
    players = await seat_sim_players(room, HUMAN_SEATS, random.Random(seed))
    await room.act(players[0].player_id, {"type": "start"})
    await asyncio.wait_for(room.finished.wait(), timeout)
    return GameResult.of(room.game)


async def run_bench(manager: RoomManager, games: int, first_seed: int = 0,
                    timeout: float = 120) -> list[GameResult]:
    # One game at a time: with the real bot this keeps under the per-minute request limit.
    return [await play_one(manager, first_seed + n, timeout) for n in range(games)]


def summarize(results: list[GameResult]) -> str:
    rounds = sum(r.rounds for r in results)
    return "\n".join([
        f"games played:   {len(results)}",
        f"humans won:     {sum(r.winner == 'humans' for r in results)}",
        f"bot won:        {sum(r.winner == 'bot' for r in results)}",
        f"mean rounds:    {statistics.mean(r.rounds for r in results):.2f}",
        f"tied votes:     {sum(r.ties for r in results)} of {rounds} rounds",
    ])


def make_manager(bot: str, scale: float, data_dir: str, version: str) -> RoomManager:
    if bot == "dummy":
        factory = dummy_bot_factory((3 * scale, 10 * scale))
    else:
        # Imported here so a free dummy run needs no API key and starts no Sentry.
        from app.bot.agent import agent_bot_factory
        from app.bot.humanizer import HumanizerConfig
        from app.config import load_settings
        from app.llm.gemini import GeminiModel
        from app.tracing.setup import init_sentry

        settings = load_settings()
        if not settings.gemini_api_key:
            raise SystemExit("--bot agent needs GEMINI_API_KEY in .env")
        init_sentry(settings.sentry_dsn, ENVIRONMENT, version)
        model = GeminiModel(settings.gemini_api_key, settings.gemini_model)
        factory = agent_bot_factory(model, HumanizerConfig().scaled(scale))
    return RoomManager(factory, version, ENVIRONMENT, min_humans=HUMAN_SEATS,
                       data_dir=data_dir, phase_time_scale=scale)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--games", type=int, default=10)
    parser.add_argument("--bot", choices=["dummy", "agent"], default="dummy")
    parser.add_argument("--scale", type=float,
                        help="phase length multiplier (default 0.01 for dummy, 1 for agent: Gemini needs real time)")
    parser.add_argument("--seed", type=int, default=0, help="first game's seed; game n uses seed + n")
    parser.add_argument("--version", default="v1", help="bot version saved with each game")
    parser.add_argument("--data-dir", default=DEFAULT_DATA_DIR)
    args = parser.parse_args()

    scale = args.scale if args.scale is not None else (0.01 if args.bot == "dummy" else 1.0)
    if args.bot == "agent":
        print(f"Real Gemini bot: about {15 * args.games}-{25 * args.games} requests of the 20 a day.")
    manager = make_manager(args.bot, scale, args.data_dir, args.version)
    # A real-time game lasts up to about 10 minutes.
    timeout = max(120, 900 * scale)
    results = asyncio.run(run_bench(manager, args.games, args.seed, timeout))
    print(summarize(results))
    print(f"saved to {args.data_dir}/games.jsonl")


if __name__ == "__main__":
    main()
