"""Makes the bot's timing and style look human.

v1 rules, kept simple on purpose:
- wait a moment to "read" before acting,
- "type" for a time proportional to the message length,
- lowercase and drop the final full stop if the persona writes that way.
"""

import random
from dataclasses import dataclass


@dataclass(frozen=True)
class HumanizerConfig:
    read_delay: tuple[float, float] = (2.0, 6.0)  # seconds before starting a turn
    ms_per_char: float = 180  # roughly 65 words per minute on a phone
    typing_jitter: tuple[float, float] = (0.5, 2.0)  # extra seconds, so it isn't robotic
    max_typing_delay: float = 12.0
    max_length: int = 200

    def scaled(self, factor: float) -> "HumanizerConfig":
        """Shorter delays for fast test games (PHASE_TIME_SCALE)."""
        return HumanizerConfig(
            read_delay=(self.read_delay[0] * factor, self.read_delay[1] * factor),
            ms_per_char=self.ms_per_char * factor,
            typing_jitter=(self.typing_jitter[0] * factor, self.typing_jitter[1] * factor),
            max_typing_delay=self.max_typing_delay * factor,
            max_length=self.max_length,
        )


def read_delay(config: HumanizerConfig, rng: random.Random) -> float:
    return rng.uniform(*config.read_delay)


def typing_delay(text: str, config: HumanizerConfig, rng: random.Random) -> float:
    seconds = len(text) * config.ms_per_char / 1000 + rng.uniform(*config.typing_jitter)
    return min(seconds, config.max_typing_delay)


def style(text: str, lowercase: bool, max_length: int = 200) -> str:
    text = text.replace("—", ", ").replace("–", "-")  # dashes in chat are an AI tell
    text = " ".join(text.split())  # collapse newlines and double spaces
    text = text.replace(" ,", ",").strip().strip('"').strip()
    if lowercase:  # casual texters: lowercase and no final full stop
        text = text.lower()
        if text.endswith(".") and not text.endswith(".."):
            text = text[:-1]
    return text[:max_length]
