"""The metrics script: which games count, and the numbers it adds up."""

import json
from collections import Counter

from analysis.metrics import exclusion_reason, format_summary, game_row, load_records, summarize, turn_rows


def turn(steps=1, tokens=100, cancelled=False, stop_reason="text", loop_ms=2000, retries=0):
    return {"round": 1, "phase": "prompt", "trigger": "phase_start", "cancelled": cancelled,
            "sent_message": not cancelled, "stop_reason": stop_reason, "error_type": None, "steps": steps,
            "retries": retries, "tool_calls": ["get_suspicion"], "input_tokens": tokens, "output_tokens": 0,
            "total_tokens": tokens, "loop_time_ms": loop_ms, "typing_delay_ms": 0}


def record(environment="solo", kind="agent", out_of_quota=False, scale=1, winner="bot", turns=None,
           gave_away=()):
    return {
        "game_id": "g1", "version": "v1", "environment": environment, "phase_time_scale": scale,
        "rounds": 3, "winner": winner, "caught_round": 3 if winner == "humans" else None,
        "bot_player_id": "bot", "real_humans": 1, "sim_players": 4,
        "bot": {"kind": kind, "model": "m", "persona": "galle", "out_of_quota": out_of_quota,
                "turns": turns if turns is not None else [turn()]},
        "gave_away": list(gave_away),
        "messages": [{"player_id": "bot"}, {"player_id": "p1"}],
    }


def test_only_real_bot_games_at_normal_speed_count():
    assert exclusion_reason(record()) is None
    assert exclusion_reason(record(environment="bench")) is None
    assert exclusion_reason(record(environment="dev")) == "environment dev"
    assert exclusion_reason(record(kind="dummy")) == "dummy bot"
    assert exclusion_reason(record(kind="dummy"), include_dummy=True) is None
    assert exclusion_reason(record(out_of_quota=True)) == "daily quota ran out mid-game"
    assert exclusion_reason(record(scale=0.25)) == "sped-up phases"
    old = record()
    old["bot"] = None
    assert exclusion_reason(old).startswith("no bot stats")


def test_game_row_counts_model_calls_and_only_real_peoples_labels():
    labels = [{"by_sim": False, "message_id": "m1"}, {"by_sim": False, "message_id": None},
              {"by_sim": True, "message_id": "m1"}]
    row = game_row(record(winner="humans", turns=[turn(steps=2, retries=1), turn(cancelled=True)],
                          gave_away=labels))
    assert row["model_calls"] == 4  # 2 steps + 1 retry + 1 step
    assert row["real_labels"] == 2 and row["real_labels_with_message"] == 1
    assert row["cancelled_turns"] == 1 and row["bot_messages"] == 1


def test_solo_and_bench_are_summarized_apart():
    records = [record(), record(winner="humans"), record(environment="bench")]
    games = [game_row(r) for r in records]
    turns = [t for r in records for t in turn_rows(r)]
    groups = summarize(games, turns)
    assert set(groups) == {("solo", "v1"), ("bench", "v1")}
    assert groups["solo", "v1"]["games"] == 2 and groups["solo", "v1"]["bot_wins"] == 1
    assert groups["solo", "v1"]["mean_caught_round"] == 3


def test_cancelled_turns_are_left_out_of_the_loop_time():
    r = record(turns=[turn(loop_ms=1000), turn(loop_ms=3000), turn(cancelled=True, loop_ms=30000)])
    groups = summarize([game_row(r)], turn_rows(r))
    assert groups["solo", "v1"]["median_loop_ms"] == 2000


def test_summary_says_why_games_were_left_out(tmp_path):
    path = tmp_path / "games.jsonl"
    path.write_text(json.dumps(record()) + "\n" + json.dumps(record(kind="dummy")) + "\n")
    assert len(load_records([path, tmp_path / "missing.jsonl"])) == 2
    text = format_summary({}, Counter({"dummy bot": 1}))
    assert "No games counted yet." in text and "1 (dummy bot)" in text
