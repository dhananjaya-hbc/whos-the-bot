"""Turn saved games into numbers: one CSV row per game and per bot turn, plus a summary.

    python -m analysis.metrics                  # real-bot games only
    python -m analysis.metrics --include-dummy  # also dummy-bot games (to try the script for free)

Reads data/games.jsonl (solo/live games) and data/bench/games.jsonl (bench games) and writes
analysis/output/games.csv and turns.csv. Results are grouped by environment and bot version,
so solo games (a real person deciding) are never averaged with bench games (scripted guesses).
"""

import argparse
import csv
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

DEFAULT_INPUTS = ["data/games.jsonl", "data/bench/games.jsonl"]
OUTPUT_DIR = "analysis/output"
COUNTED_ENVIRONMENTS = {"live", "solo", "bench"}


def load_records(paths: list[str | Path]) -> list[dict]:
    records = []
    for path in map(Path, paths):
        if path.exists():
            records += [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return records


def exclusion_reason(record: dict, include_dummy: bool = False) -> str | None:
    """Why a game is left out of the numbers, or None if it counts."""
    bot = record.get("bot")
    if record["environment"] not in COUNTED_ENVIRONMENTS:
        return f"environment {record['environment']}"
    if bot is None:
        return "no bot stats (saved before they were recorded)"
    if bot["kind"] == "dummy" and not include_dummy:
        return "dummy bot"
    if bot["out_of_quota"]:
        return "daily quota ran out mid-game"
    if record["phase_time_scale"] != 1 and bot["kind"] != "dummy":
        return "sped-up phases"  # the real bot had less time than in a normal game
    return None


def turn_rows(record: dict) -> list[dict]:
    return [{"game_id": record["game_id"], "environment": record["environment"],
             "version": record["version"], **{k: v for k, v in turn.items() if k != "tool_calls"},
             "tool_calls": " ".join(turn["tool_calls"])}
            for turn in record["bot"]["turns"]]


def game_row(record: dict) -> dict:
    turns = record["bot"]["turns"]
    real_labels = [g for g in record["gave_away"] if not g["by_sim"]]
    return {
        "game_id": record["game_id"],
        "environment": record["environment"],
        "version": record["version"],
        "bot_kind": record["bot"]["kind"],
        "persona": record["bot"]["persona"],
        "real_humans": record["real_humans"],
        "sim_players": record["sim_players"],
        "winner": record["winner"],
        "rounds": record["rounds"],
        "caught_round": record["caught_round"],
        "bot_messages": sum(m["player_id"] == record["bot_player_id"] for m in record["messages"]),
        "real_labels": len(real_labels),
        "real_labels_with_message": sum(g["message_id"] is not None for g in real_labels),
        "turns": len(turns),
        "model_calls": sum(t["steps"] + t["retries"] for t in turns),
        "total_tokens": sum(t["total_tokens"] for t in turns),
        "cancelled_turns": sum(t["cancelled"] for t in turns),
        "error_turns": sum(t["stop_reason"] == "error" for t in turns),
        "retries": sum(t["retries"] for t in turns),
    }


def summarize(games: list[dict], turns: list[dict]) -> dict[tuple[str, str], dict]:
    """Per (environment, version): the numbers the write-up compares."""
    groups: dict[tuple[str, str], dict] = {}
    turns_by_group = defaultdict(list)
    for turn in turns:
        turns_by_group[turn["environment"], turn["version"]].append(turn)
    games_by_group = defaultdict(list)
    for game in games:
        games_by_group[game["environment"], game["version"]].append(game)

    for key, group in sorted(games_by_group.items()):
        group_turns = turns_by_group[key]
        timed = [t["loop_time_ms"] for t in group_turns if t["loop_time_ms"] is not None and not t["cancelled"]]
        caught = [g["caught_round"] for g in group if g["caught_round"] is not None]
        groups[key] = {
            "games": len(group),
            "bot_wins": sum(g["winner"] == "bot" for g in group),
            "mean_rounds": statistics.mean(g["rounds"] for g in group),
            "mean_caught_round": statistics.mean(caught) if caught else None,
            "real_labels": sum(g["real_labels"] for g in group),
            "real_labels_with_message": sum(g["real_labels_with_message"] for g in group),
            "model_calls_per_game": statistics.mean(g["model_calls"] for g in group),
            "tokens_per_game": statistics.mean(g["total_tokens"] for g in group),
            "turns": len(group_turns),
            "cancelled_turns": sum(t["cancelled"] for t in group_turns),
            "error_turns": sum(t["stop_reason"] == "error" for t in group_turns),
            "median_loop_ms": statistics.median(timed) if timed else None,
        }
    return groups


def format_summary(groups: dict, excluded: Counter) -> str:
    lines = []
    for (environment, version), s in groups.items():
        caught = f"{s['mean_caught_round']:.1f}" if s["mean_caught_round"] is not None else "-"
        loop = f"{s['median_loop_ms'] / 1000:.1f} s" if s["median_loop_ms"] is not None else "-"
        lines += [
            f"== {environment} / {version}: {s['games']} games" + ("  (few games: read as anecdotes)" if s["games"] < 5 else ""),
            f"   bot won {s['bot_wins']} of {s['games']}, mean rounds {s['mean_rounds']:.1f}, caught in round {caught}",
            f"   gave-away labels from real people: {s['real_labels']} ({s['real_labels_with_message']} picked a message)",
            f"   per game: {s['model_calls_per_game']:.1f} model calls, {s['tokens_per_game']:.0f} tokens",
            f"   turns: {s['turns']}, cancelled {s['cancelled_turns']}, errors {s['error_turns']}, median loop {loop}",
        ]
    if not groups:
        lines.append("No games counted yet.")
    if excluded:
        lines.append("Left out: " + ", ".join(f"{n} ({reason})" for reason, n in excluded.most_common()))
    return "\n".join(lines)


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else [])
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("inputs", nargs="*", default=DEFAULT_INPUTS, help="games.jsonl files to read")
    parser.add_argument("--include-dummy", action="store_true")
    parser.add_argument("--output-dir", default=OUTPUT_DIR)
    args = parser.parse_args()

    counted, excluded = [], Counter()
    for record in load_records(args.inputs):
        reason = exclusion_reason(record, args.include_dummy)
        if reason:
            excluded[reason] += 1
        else:
            counted.append(record)

    games = [game_row(r) for r in counted]
    turns = [row for r in counted for row in turn_rows(r)]
    write_csv(Path(args.output_dir) / "games.csv", games)
    write_csv(Path(args.output_dir) / "turns.csv", turns)
    print(format_summary(summarize(games, turns), excluded))
    print(f"CSV files in {args.output_dir}/")


if __name__ == "__main__":
    main()
