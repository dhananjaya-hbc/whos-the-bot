"""Gemini through the google-genai SDK (generate_content API)."""

from google import genai
from google.genai import errors, types

from app.llm.base import ModelOverloaded, ModelResponse, QuotaExceeded, ToolCall, ToolSpec, Usage

DEFAULT_MODEL = "gemini-3.8-flash"
DEFAULT_TIMEOUT_SECONDS = 30


class GeminiModel:
    provider = "gcp.gemini"  # matches Sentry's own Gemini integration, so cost lookup works

    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS):
        self.model = model
        # By default the SDK silently retries up to 5 times with waits of up to 60 s, so one
        # "call" took 86-121 s during a Gemini overload. A game turn can't wait that long, and
        # hidden retries would look like one slow call. One attempt, with a timeout, instead.
        self._client = genai.Client(api_key=api_key, http_options=types.HttpOptions(
            timeout=int(timeout_seconds * 1000),  # milliseconds
            retry_options=types.HttpRetryOptions(attempts=1),
        ))

    async def generate(self, system: str, history: list, tools: list[ToolSpec]) -> ModelResponse:
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[types.Tool(function_declarations=[
                types.FunctionDeclaration(name=t.name, description=t.description,
                                          parameters_json_schema=t.parameters)
                for t in tools
            ])] if tools else None,
            # We run tools ourselves, so every tool call is visible (and traceable).
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        try:
            response = await self._client.aio.models.generate_content(
                model=self.model, contents=history, config=config)
        except errors.APIError as error:
            raise translate_error(error) from error

        candidate = response.candidates[0] if response.candidates else None
        usage = response.usage_metadata
        reasoning = (usage.thoughts_token_count or 0) if usage else 0
        return ModelResponse(
            text=_visible_text(candidate),
            tool_calls=[ToolCall(id=c.id, name=c.name, args=dict(c.args or {}))
                        for c in (response.function_calls or [])],
            usage=Usage(
                input_tokens=(usage.prompt_token_count or 0) if usage else 0,
                output_tokens=((usage.candidates_token_count or 0) + reasoning) if usage else 0,
                reasoning_tokens=reasoning,
                total_tokens=(usage.total_token_count or 0) if usage else 0,
            ),
            model=response.model_version or self.model,
            message=candidate.content if candidate and candidate.content else
                    types.Content(role="model", parts=[]),
            finish_reason=candidate.finish_reason.value if candidate and candidate.finish_reason else None,
            response_id=response.response_id,
        )

    def user_message(self, text: str) -> types.Content:
        return types.Content(role="user", parts=[types.Part.from_text(text=text)])

    def tool_results_message(self, results: list[tuple[ToolCall, dict]]) -> types.Content:
        return types.Content(role="user", parts=[
            types.Part.from_function_response(name=call.name, response=result, id=call.id)
            for call, result in results
        ])


def translate_error(error: errors.APIError) -> Exception:
    """Turn Gemini's overload and quota errors into errors the agent knows how to handle."""
    if error.code in (503, 504):
        return ModelOverloaded(str(error))
    if error.code == 429:
        message = str(error).lower()
        return QuotaExceeded(str(error), daily="per day" in message or "perday" in message)
    return error


def _visible_text(candidate) -> str:
    """The reply text without the model's hidden thoughts."""
    if not candidate or not candidate.content or not candidate.content.parts:
        return ""
    return "".join(p.text for p in candidate.content.parts if p.text and not p.thought).strip()
