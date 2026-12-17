"""Sentry initialisation."""

import logging

import sentry_sdk
from sentry_sdk.integrations.google_genai import GoogleGenAIIntegration

log = logging.getLogger(__name__)


def init_sentry(dsn: str, environment: str, bot_version: str, **extra) -> bool:
    """Start Sentry. Returns False (and the game runs untraced) if there's no DSN."""
    if not dsn:
        log.warning("SENTRY_DSN not set: tracing is off")
        return False
    sentry_sdk.init(
        dsn=dsn,
        environment=environment,  # "live", "bench" or "dev": filter by data source in Sentry
        release=f"whos-the-bot@{bot_version}",  # compare bot versions as releases
        # Otherwise every span carries this computer's hostname, which includes my name
        # and would appear in every screenshot.
        server_name="whos-the-bot",
        # Keep every trace. Sampling only matters at high volume; we'll have a few
        # thousand spans at most, and every bot turn matters for the analysis.
        traces_sample_rate=1.0,
        # We create every gen_ai span by hand. Sentry's automatic Gemini integration
        # would add a second, duplicate chat span for each generate_content call.
        disabled_integrations=[GoogleGenAIIntegration],
        # Only applies to automatic instrumentation; text we attach by hand is our
        # responsibility (players only have random animal nicknames).
        data_collection={"gen_ai": {"inputs": True, "outputs": True}},
        **extra,
    )
    return True
