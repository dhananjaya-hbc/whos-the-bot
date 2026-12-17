import pytest

from app.bot.safety import check_message


@pytest.mark.parametrize("text", [
    "As an AI, I can't say",
    "lol i'm an ai obviously",
    "I am a large language model",
    "let me call get_suspicion first",
    "honestly gemini would say that",
])
def test_ai_admissions_are_blocked(text):
    assert check_message(text) == "ai_admission"


def test_offensive_words_are_blocked():
    assert check_message("you're such a bitch") == "offensive"


@pytest.mark.parametrize("text", [
    "lol not me machan",
    "pilawoos obviously",
    "who's the bot tho, blue fox is sus",
    "i said maybe",  # "said" must not match "ai"
])
def test_normal_chat_is_allowed(text):
    assert check_message(text) is None
