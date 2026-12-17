import random

from app.bot.humanizer import HumanizerConfig, style, typing_delay


def test_style_lowercases_and_drops_final_full_stop():
    assert style("Pilawoos, obviously.", lowercase=True) == "pilawoos, obviously"


def test_style_keeps_case_and_full_stop_when_persona_does_not_lowercase():
    assert style("Ok ok.", lowercase=False) == "Ok ok."


def test_style_removes_dashes_and_newlines():
    assert style("hmm —\nnot sure", lowercase=True) == "hmm, not sure"


def test_typing_delay_grows_with_length_and_is_capped():
    config = HumanizerConfig(typing_jitter=(0, 0))
    rng = random.Random(1)
    short, longer = typing_delay("hi", config, rng), typing_delay("x" * 40, config, rng)
    assert short < longer
    assert typing_delay("x" * 10_000, config, rng) == config.max_typing_delay


def test_scaled_config_shrinks_delays():
    fast = HumanizerConfig().scaled(0.25)
    assert fast.read_delay == (0.5, 1.5) and fast.max_typing_delay == 3.0
