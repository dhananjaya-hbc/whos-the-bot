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

---

## Phase 2: The AI bot, v1 (17 Dec 2026)

### Concepts
- **Agent loop:** send the system prompt, history and tool specs to the model. If it asks for tools, run them, add the results to the history and call again, up to `max_steps`. Stop when it answers with plain text.
- **Manual function calling:** the SDK's automatic function calling is off, so every model call and every tool call goes through our code, where it can be traced.
- **Thought signatures:** Gemini's reply (`candidate.content`) must go back into the history unchanged, or later steps lose the model's reasoning.
- **Humanizer:** a read delay, then a typing delay (about 180 ms per character with jitter, capped), then style rules (lowercase, no em dashes). A bot that replies instantly and perfectly is easy to spot.
- **Safety check before sending:** a message that admits to being an AI, or is offensive, is never sent.

### Decisions
- A **`ChatModel` protocol** with Gemini behind it, so tests use a fake model and a second model could be added later.
- **SDK retries disabled** (`attempts=1`) and a **30 s timeout.** The hidden default of 5 retries made single calls take 86–121 s.
- **Model `gemini-3.8-flash`**, not `gemini-4-hydrogen`, which returned 503 on every call.
- Three personas (Galle student, Colombo intern, Kandy teacher). Formal personas keep capitals and full stops.
- `cast_vote` is offered **only in the vote phase**, and the bot falls back to a random vote if the model doesn't vote.

### Mistakes and fixes
- `style()` turned "hmm - not sure" into "hmm ,  not sure": dashes were replaced after whitespace was collapsed. Fixed the order.
- The full stop was stripped for every persona. Fixed: only for lowercase personas.
- `get_suspicion` and the third persona: Claude wrote them at my request (short on time).

### Status
- Not yet a full real game against Gemini: on 17 Dec Gemini returned 503/504 on most calls (Google overload).

---

## Phase 3: Agent tracing with Sentry (17 Dec 2026)

### Concepts
- **Span tree:** a bot turn is an `invoke_agent` span, with `chat`, `execute_tool` and `bot.humanize` children. Sentry's AI Agents views read the `gen_ai.*` attributes on these spans.
- **Trace vs conversation:** one trace per bot turn. All turns in a game share a conversation ID (the game id), so the game reads as one Conversation.
- **Scopes:** where Sentry keeps context (conversation id, propagation). `isolation_scope()` keeps one turn's context from leaking into another.
- **Span links:** after the game, a `bot.turn_label` span per bot message links back to the turn that wrote it and records whether players picked it as "the message that gave it away". That joins the outcome to the trace.
- **Cancelled is not failed:** when a phase ends mid-turn, the span is marked `bot.cancelled = true` and stays "ok". Model errors are marked as errors and also create an Issue.
- **Attribute types:** Sentry stores booleans and numbers with types; in the API they're queried as `tags[bot.cancelled,boolean]`.
- **Cost:** Sentry prices `gemini-3.8-flash` itself from the token counts: the first real minigame call (1,038 tokens) cost $0.0024.

### Decisions
- Typing delay is a child span of the turn, so the trace shows "thinking" vs "typing" time.
- `server_name="whos-the-bot"`, so the laptop's hostname doesn't end up in screenshots.
- `traces_sample_rate=1.0`: every turn is kept. A game has about 20 bot turns, far below any quota, and every trace is evidence.
- A **read-only Sentry token** (in `.env`) so traces can be checked from scripts.

### Mistakes and fixes
- The conversation id was set on the isolation scope; spans read it from the current scope. Fixed with `sentry_sdk.ai.set_conversation_id`.
- **All turns were in one 47 s trace** in the server, nested under the WebSocket span. `new_trace()` doesn't change which span is the parent. Fixed by starting turns with `parent_span=None`. The tests had missed it because tests have no WebSocket span, so a new test reproduces it.
- The `tool_span` game attributes exercise: Claude wrote it at my request.

### Observations (real data)
- Test games at `PHASE_TIME_SCALE=0.25`: most bot turns were cut off when the phase ended (prompt 14 s, discussion 11 s) because Gemini was slow or overloaded. The bot sent **no messages and no vote**. If this happens in real games, a bot that never votes is a giveaway. Candidate for v2, if live traces show it.
- One minigame turn completed: 9.6 s, 1 step, 1,038 tokens. One discussion turn failed with 503 after 2.3 s.
- With `MIN_HUMANS=2` a game always ends in round 1, because "2 humans left" is true from the start. Use 3 tabs and `MIN_HUMANS=3`.

### First real game with the bot talking (18 Dec 2026)
Played in the browser, still at `PHASE_TIME_SCALE=0.25` and `MIN_HUMANS=2`, with 4 humans.
- **Humans won**: the bot (Kandy teacher persona) was caught in round 2 by a single vote.
- **The bot's first real message:** "History. Never could remember all those dates." It called `recall_persona_facts` first; typing delay 2.3 s.
- Sentry showed the whole chain: 10 turns, each its own trace, plus the game summary and a turn label linking that message back to its turn.
- Only 3 of 10 turns finished. The other 7 were cut off by the short phases, but **they still used up Gemini requests**.
- **Cost: $0.0058 for the game** (Sentry's price for the 3 finished turns).
- Nobody answered "Which message gave it away?": the phase lasts only 7.5 s at 0.25 speed.
- The page sometimes loads without styling: Tailwind comes from a CDN and Safari didn't load it.

### Free-tier limit
- A discussion turn failed with a 429, which became Issue WHOS-THE-BOT-3: **`gemini-3.8-flash` free tier = 20 requests per day**, reset at midnight Pacific (1:30 PM in Sri Lanka). One short game used about 15 requests.
- Decision: stay on the free tier (no billing). Real-Gemini requests are now the scarce resource. Real games are played at full speed so no request is wasted on a turn that gets cut off. Tests use the fake model or the dummy bot.
- **Lesson:** Sentry found the quota problem. The terminal only showed a warning, and Issues gave the exact quota name and limit.
- Fix: the game record now keeps every round's prompt and minigame answers (they were cleared each round and never saved).

### First full-speed game (19 Dec 2026)
3 tabs, `PHASE_TIME_SCALE=1`, `MIN_HUMANS=3`. Lasted 174 s.
- **The bot won in round 1.** The humans voted out a human (the bot's vote joined theirs). With 3 humans, one wrong vote leaves 2, so the bot wins at once.
- The bot's prompt answer was "hotel de pilawoos cheese kottu at 2am hits different fr 😭", the only fluent answer next to "nana", "Ricorn" and "bika". One human voted for the bot anyway.
- **Gemini took about 33 s** for that reply, and typing added 11.7 s, so the bot answered last, about 45 s into a 60 s phase.
- The minigame and vote calls failed with 503 errors (Issue WHOS-THE-BOT-2). **The fallbacks worked:** the bot guessed the minigame answers and still voted (`bot.fallback_vote = true` in the trace).
- The discussion turn was cut off: nobody chatted, and Gemini hadn't answered when the 45 s ended.
- **Only 4 Gemini requests** for the whole game (about $0.0013), well within the 20 per day.
- Phase 3 works in a real game: one trace per turn, errors as Issues, cut-off turns marked, and the turn label linking the bot's message to its turn.

## Phase 4: Data sources (20 Dec 2026)

### Decisions
- **Free tier only, one model.** The bot stays on `gemini-3.8-flash`. The brief planned LLM agents as bench players, but with 20 requests a day there aren't enough for them. **Bench players are scripted instead** (`sim/players.py`: 5 personalities, suspicion from answer timing, polish and mentions).
- **No friends available, so the `live` data source became `solo`**: one real person plus `SIM_PLAYERS=4` scripted players. See `docs/SOLO_TESTING.md`.
- Bench games use the dummy bot by default (free). They test the code, not the bot.

### What was built
- **Bot budget:** at most 2 model calls per turn and one discussion message per round. One retry on 503/504 if the phase has time left. After a daily-quota error, no more calls that game: the bot uses its fallbacks instead.
- **Provider-neutral errors** (`ModelOverloaded`, `QuotaExceeded`), so the agent doesn't depend on Gemini's error classes.
- **Scripted players** join rooms through `send_json`, like a browser. They are marked `is_sim`, counted apart in records (`real_humans` and `sim_players`) and in Sentry, and only real people's gave-away picks count as labels.
- **Bench runner** `python -m sim.run`. **Metrics** `python -m analysis.metrics`: per-game and per-turn CSVs, solo and bench kept apart, and the summary says which games were left out and why.
- **Each game record keeps the bot's turn stats** (calls, tokens, timings, cancelled turns), so the numbers don't depend on reading them back from Sentry.

### Lesson: simulated vs real data
- 20 bench games against the dummy bot: **the bot won 17**, with 16 tied votes in 75 rounds. The dummy bot only posts fixed lines, so this measures the *scripted players* (weak detectives), not the bot.
- **Simulated data answers "does it run?"** (crashes, timings, whether every phase ends). **Real data answers "does it fool people?"** Mixing them would make the bot look better than it is, so they are never averaged together.
- The earlier Gemini games (18 and 19 Dec) were `dev` games at test settings without turn stats. They're kept as stories, not numbers.
- With one real person and a few games, results are **case studies backed by traces**, not statistics. The write-up must say so.

### Checked
- The phone joined over the laptop's hotspot (`--host 0.0.0.0`) and played a full game against the dummy bot.
