"""The interface every model provider implements.

The agent only talks to this interface, so Gemini can later be swapped for an
open-weight model without touching the agent loop.

The conversation history is a list of provider-specific message objects. The
agent never looks inside them: it asks the provider to build them and passes
them back unchanged. (Gemini needs its own replies sent back exactly as they
came, including hidden "thought signatures", or tool calling breaks.)
"""

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict  # JSON Schema for the arguments


@dataclass
class ToolCall:
    id: str | None
    name: str
    args: dict


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0  # includes reasoning tokens, as Sentry counts them
    reasoning_tokens: int = 0
    total_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.reasoning_tokens + other.reasoning_tokens,
            self.total_tokens + other.total_tokens,
        )


@dataclass
class ModelResponse:
    text: str
    tool_calls: list[ToolCall]
    usage: Usage
    model: str  # the model that actually answered
    message: Any  # provider-specific reply, appended to the history as-is
    finish_reason: str | None = None
    response_id: str | None = None
    extra: dict = field(default_factory=dict)


class ChatModel(Protocol):
    provider: str  # e.g. "gcp.gemini"; Sentry's gen_ai.provider.name
    model: str  # the requested model id

    async def generate(self, system: str, history: list, tools: list[ToolSpec]) -> ModelResponse: ...

    def user_message(self, text: str) -> Any: ...

    def tool_results_message(self, results: list[tuple[ToolCall, dict]]) -> Any: ...


class ModelOverloaded(Exception):
    """The provider is busy or timed out (Gemini 503/504). Trying again later may work."""


class QuotaExceeded(Exception):
    """A rate limit was hit (Gemini 429). `daily` means nothing will work until the reset."""

    def __init__(self, message: str, daily: bool):
        super().__init__(message)
        self.daily = daily
