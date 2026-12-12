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

---

## Phase 1: Playable game, no AI (12 Dec 2026)

### Concepts
- **WebSockets vs HTTP:** HTTP is one request, one response. Chat needs the server to push updates at any time, so each player keeps one WebSocket open. Creating a room is still plain HTTP (`POST /api/rooms`).
- **asyncio tasks:** each phase timer is a task (`asyncio.create_task`) that sleeps until the deadline. Tasks only switch at `await`, so engine functions (which never await) can't be interrupted halfway, and no locks are needed.
- **Stale timers:** when a phase ends early (everyone voted), the old timer is cancelled, and it also checks the phase and round haven't changed before acting.
- **The server owns the state:** the browser only gets `view_for(game, player)`. The bot's identity and other players' votes never reach the browser until game over, so inspecting the page can't reveal the bot.
- **State machine:** one current phase, and `advance()` is the only place phases change. Every action checks the phase first.
- **Testability by design:** rules take `now` and a seeded `random.Random` as arguments, so tests are deterministic and need no sleeping.

### Decisions
- The **server assigns names and avatars** to everyone, so the bot's name can't stand out and nobody types a real name.
- **Max 6 rounds** (the bot wins if it survives). Without it, ties could make a game endless.
- Eliminated players **spectate**; every human (eliminated or not) answers "Which message gave it away?"
- `MIN_HUMANS` and `PHASE_TIME_SCALE` for solo testing; both are saved with each game.
- **`sessionStorage`** for the player id (per tab), not `localStorage` (shared across tabs).
- Chat text is **HTML-escaped** before rendering, to prevent script injection.

### Mistakes and fixes
- `tally_votes` and its tests: Claude wrote them at my request (short on time). Key idea: `Counter(votes.values())`, then a tie for the top count means no elimination.
- A test called `started_game()` twice and compared ids from two different games. The bug was in the test, not the engine.

### Status
- 27 tests passing. Two manual browser games played (both bot wins).
- **Not yet seen in a browser:** the humans-win path and the gave-away screen. Covered by engine and storage tests only.
