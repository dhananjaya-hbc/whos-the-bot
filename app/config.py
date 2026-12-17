"""Settings read from the environment (.env in development)."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

from app.game.models import HUMAN_SEATS
from app.llm.gemini import DEFAULT_MODEL


@dataclass(frozen=True)
class Settings:
    app_env: str
    bot_version: str
    min_humans: int
    # Multiplies every phase length. 0.25 makes a 60 s phase last 15 s, which helps
    # when testing by hand. Saved with each game so fast games can be filtered out.
    phase_time_scale: float
    data_dir: str
    bot_kind: str  # "agent" (Gemini) or "dummy" (fixed lines, no API calls)
    gemini_api_key: str
    gemini_model: str
    sentry_dsn: str


def load_settings() -> Settings:
    load_dotenv()
    return Settings(
        app_env=os.environ.get("APP_ENV", "dev"),
        bot_version=os.environ.get("BOT_VERSION", "v0"),
        min_humans=int(os.environ.get("MIN_HUMANS", HUMAN_SEATS)),
        phase_time_scale=float(os.environ.get("PHASE_TIME_SCALE", 1.0)),
        data_dir=os.environ.get("DATA_DIR", "data"),
        bot_kind=os.environ.get("BOT_KIND", "agent"),
        gemini_api_key=os.environ.get("GEMINI_API_KEY", ""),
        gemini_model=os.environ.get("GEMINI_MODEL", DEFAULT_MODEL),
        sentry_dsn=os.environ.get("SENTRY_DSN", ""),
    )
