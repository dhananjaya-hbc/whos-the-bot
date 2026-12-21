"""Settings from the environment."""

import pytest

from app.config import load_settings


def test_sim_players_default_to_none(monkeypatch):
    monkeypatch.delenv("SIM_PLAYERS", raising=False)
    monkeypatch.setattr("app.config.load_dotenv", lambda: None)  # ignore the real .env
    assert load_settings().sim_players == 0


def test_sim_players_must_leave_a_seat_for_a_real_person(monkeypatch):
    monkeypatch.setattr("app.config.load_dotenv", lambda: None)
    monkeypatch.setenv("SIM_PLAYERS", "5")
    with pytest.raises(ValueError, match="at most 4"):
        load_settings()
