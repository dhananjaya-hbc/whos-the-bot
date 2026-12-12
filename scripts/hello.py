"""Smoke test: one Gemini call wrapped in Sentry spans, plus one test event.

Run from the project root:  python scripts/hello.py
Then look in Sentry: Issues (the test message) and Explore -> Traces (the spans).
"""

import json
import os
import time

import sentry_sdk
from dotenv import load_dotenv
from google import genai
from sentry_sdk.integrations.google_genai import GoogleGenAIIntegration

MODEL = "gemini-4-hydrogen"
PROMPT = (
    "You're a casual university student in Sri Lanka. "
    "In one short sentence, where's the best kottu in your city?"
)


def init_sentry() -> None:
    sentry_sdk.init(
        dsn=os.environ["SENTRY_DSN"],
        environment=os.environ.get("APP_ENV", "dev"),
        release=f"whos-the-bot@{os.environ.get('BOT_VERSION', 'v0')}",
        traces_sample_rate=1.0,  # keep every trace; fine at our tiny volume
        # We create gen_ai spans by hand. The auto integration would add
        # duplicate spans for the same generate_content call.
        disabled_integrations=[GoogleGenAIIntegration],
    )


def ask_gemini(client: genai.Client) -> str:
    input_messages = [{"role": "user", "parts": [{"type": "text", "content": PROMPT}]}]

    with sentry_sdk.start_span(
        name=f"chat {MODEL}",
        attributes={
            "sentry.op": "gen_ai.chat",
            "gen_ai.operation.name": "chat",
            "gen_ai.provider.name": "gcp.gemini",
            "gen_ai.request.model": MODEL,
            # Span attributes must be primitives, so lists/dicts go in as JSON strings.
            "gen_ai.input.messages": json.dumps(input_messages),
        },
    ) as span:
        response = client.models.generate_content(model=MODEL, contents=PROMPT)

        usage = response.usage_metadata
        # Sentry counts reasoning ("thought") tokens as part of output tokens.
        output_tokens = (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)

        span.set_attribute("gen_ai.response.model", response.model_version or MODEL)
        span.set_attribute("gen_ai.usage.input_tokens", usage.prompt_token_count or 0)
        span.set_attribute("gen_ai.usage.output_tokens", output_tokens)
        span.set_attribute("gen_ai.usage.reasoning.output_tokens", usage.thoughts_token_count or 0)
        span.set_attribute("gen_ai.usage.total_tokens", usage.total_token_count or 0)
        span.set_attribute(
            "gen_ai.output.messages",
            json.dumps([{"role": "assistant", "parts": [{"type": "text", "content": response.text}]}]),
        )

        # TODO(you): add a custom attribute "bot.version" to this span.
        #   - Read the value from the BOT_VERSION environment variable (default "v0").
        #   - Use span.set_attribute(key, value), the same as the lines above.
        #   - Afterwards, find it in Sentry: open the trace, click the chat span,
        #     and look in its attribute list.
        # This is the same attribute you'll put on every bot span in Phase 3.

        print(f"model:   {response.model_version}")
        print(f"tokens:  input={usage.prompt_token_count} output={output_tokens} "
              f"(thoughts={usage.thoughts_token_count}) total={usage.total_token_count}")
        return response.text


def main() -> None:
    load_dotenv()
    init_sentry()
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    # The root span. The chat span opened inside it becomes its child,
    # and together they form one trace.
    with sentry_sdk.start_span(name="hello smoke test", attributes={"sentry.op": "script"}):
        started = time.perf_counter()
        reply = ask_gemini(client)
        print(f"latency: {time.perf_counter() - started:.2f}s")
        print(f"reply:   {reply}")

    sentry_sdk.capture_message("Hello from Who's the Bot (smoke test)")
    sentry_sdk.flush()  # a short script can exit before events are sent; wait for them
    print("sent to Sentry: 1 trace, 1 test message")


if __name__ == "__main__":
    main()
