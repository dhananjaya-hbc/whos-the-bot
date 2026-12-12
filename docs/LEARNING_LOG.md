# Learning Log

One section per phase: concepts learned, mistakes made, what fixed them, and observations worth keeping for the DEV post.

---

## Phase 0: Setup and foundations (11–12 Dec 2026)

### Concepts
- **Span:** one timed operation with a name, start, end and key/value attributes. Spans nest.
- **Trace:** the whole tree of spans for one task (for example one bot turn).
- **Transaction:** Sentry's older name for the top span of a trace in one service. In SDK 3.x spans are streamed individually, so it's now just the root span (segment).
- **Observability for agents:** logs say *that* something happened; traces show *where time and tokens went* across model calls and tool calls, which matters because agents take different paths for the same input.
- **Tokens and latency:** tokens drive cost and free-tier rate limits. In this game latency is also part of the disguise: a bot that replies at the wrong speed looks like a bot.
- **Span attributes are primitives only:** messages and other lists/dicts must be stored as JSON strings.

### Decisions
- **Python 3.13**, not the system 3.15, because libraries with compiled parts can lag on new Python versions.
- **Model `gemini-4-hydrogen`**, Google's current recommendation for new projects (aistudio.google.com/docs/models).
- **`client.models.generate_content`** rather than the newer Interactions API: mature function calling and clear token fields.
- **Sentry's automatic Gemini integration is disabled** (`disabled_integrations=[GoogleGenAIIntegration]`). It's on by default in SDK 3.x and would create duplicate chat spans next to our manual ones.
- **Provider name `gcp.gemini`**, matching Sentry's own Gemini integration so cost lookup works.
- **Output tokens = candidates + thoughts**, because Sentry's `gen_ai.usage.output_tokens` includes reasoning tokens.

### Mistakes and fixes
- Saved secrets in `.enc` instead of `.env`. `python-dotenv` wouldn't read it, and `.gitignore` didn't cover it, so `git add .` would have committed the API key. Fixed by renaming it to `.env` and checking `git status` was clean. **Lesson:** after creating a secrets file, run `git status` to confirm it's ignored.

### Observations (real data)
- First smoke-test call (`scripts/hello.py`, one-sentence answer): input 62 tokens, output 671 tokens, of which **643 were thinking tokens**. Latency 6.49 s. The visible reply was about 28 tokens. *Question for later:* does default thinking make the bot slow and costly in real game turns? Check this against game traces in Phase 5 before changing anything.
