"""Last check before the bot sends a message.

Blocks two things: the bot admitting it's an AI (or leaking that it's a model),
and offensive language. The system prompt already asks for neither; this is the
safety net for when the model ignores it.
"""

import re

AI_ADMISSION = re.compile(
    r"\b(as an ai|i(?: am|'m) an ai|ai (?:language )?model|language model|large language model|"
    r"artificial intelligence|chatbot|virtual assistant|ai assistant|gemini|openai|chatgpt|"
    r"anthropic|google ai|my training|i was trained|system prompt|function call|get_\w+|cast_vote)\b",
    re.IGNORECASE,
)

# A short list of slurs and strong insults is enough for a friendly game.
OFFENSIVE = re.compile(
    r"\b(fuck\w*|shit\w*|bitch\w*|bastard\w*|cunt\w*|dick\w*|whore\w*|slut\w*|retard\w*|"
    r"pakaya|ponnaya|hutta|huththa|keriya)\b",
    re.IGNORECASE,
)


def check_message(text: str) -> str | None:
    """Return why the message must not be sent, or None if it's fine."""
    if AI_ADMISSION.search(text):
        return "ai_admission"
    if OFFENSIVE.search(text):
        return "offensive"
    return None
