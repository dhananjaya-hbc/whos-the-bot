"""Settings read from the environment (.env in development)."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

from app.game.models import HUMAN_SEATS


@dataclass(frozen=True)
class Settings:
    app_env: str
    bot_version: str
    min_humans: int
    # Multiplies every phase length. 0.25 makes a 60 s phase last 15 s, which helps
    # when testing by hand. Saved with each game so fast games can be filtered out.
    phase_time_scale: float
    data_dir: str


def load_settings() -> Settings:
    load_dotenv()
    return Settings(
        app_env=os.environ.get("APP_ENV", "dev"),
        bot_version=os.environ.get("BOT_VERSION", "v0"),
        min_humans=int(os.environ.get("MIN_HUMANS", HUMAN_SEATS)),
        phase_time_scale=float(os.environ.get("PHASE_TIME_SCALE", 1.0)),
        data_dir=os.environ.get("DATA_DIR", "data"),
    )
