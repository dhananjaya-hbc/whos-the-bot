# Who's the Bot? — Build Brief for Claude Code (Learning Mode)

> **How to use this file**
> 1. Create an empty folder for the project and open Claude Code in it.
> 2. Save this file in the folder as `PROJECT_BRIEF.md`.
> 3. Send Claude Code this first message:
>    *"Read PROJECT_BRIEF.md carefully. Follow the Learning Mode rules. Start with Phase 0 only."*
> 4. After each phase, say *"Phase N done, start Phase N+1"* only when you understand everything in that phase.

---

## 1. Who I am and what I want

I'm Dhananjaya, an IT undergraduate (University of Moratuwa). I know React, Next.js, TypeScript, Node.js, Python and PostgreSQL. I'm passionate about **AI engineering** (agents, tool use, LLM apps).

I have two goals, and both matter equally:

1. **Win the DEV × Sentry Agent Tracing Challenge** with this project.
2. **Learn deeply while building**: agent design, tool calling, real-time apps, and observability/tracing. I don't want code I can't explain.

---

## 2. The project

**Who's the Bot?** is a social deduction game. Six players sit in a chat room: **5 humans and 1 AI agent pretending to be human**. Each round, everyone answers a prompt, plays a quick mini-game, discusses, then votes privately for who they think the bot is. Humans win by voting out the bot. The bot wins if it survives until only 2 humans remain.

For this challenge, **there is no blockchain**. That comes later as a separate personal project phase. Do not add Midnight or Cardano code.

### Game rules (MVP)
- 6 seats: 5 humans + 1 bot. Anonymous nicknames and avatars (for example "Blue Fox"); no real names.
- The bot's seat is chosen randomly at game start.
- Each round:
  1. **Prompt phase (60 s):** everyone answers a question in group chat (for example "Best kottu place in your city?").
  2. **Mini-game (60 s):** one type only in the MVP: 5 rapid-fire yes/no questions.
  3. **Discussion (45 s):** free chat.
  4. **Vote (15 s):** each player votes for one other player. One vote each.
- Most votes = eliminated. A tie = nobody is eliminated.
- If a human is eliminated: show "Human. The bot is still among you."
- If the bot is eliminated: humans win. Then ask every human: **"Which message gave it away?"** (they tap one of the bot's messages, or "None / just a guess").
- If only 2 humans remain: the bot wins.
- At game end, reveal which seat was the bot.

---

## 3. The challenge I'm entering

**DEV × Sentry Agent Tracing Challenge**
- Task: pick an AI agent, trace it with Sentry Agent Tracing, write a DEV post about what the traces showed: performance (latency, tokens, cost), what went wrong, and how I fixed it.
- **Deadline: 27 Dec 2026, 11:59 PM PST (28 Dec, 1:29 PM Sri Lanka time). My target is to publish on 26 Dec.**
- Judging criteria: (1) meaningful use of Sentry Agent Tracing, (2) how clearly the traces are explained, (3) originality and creativity.
- Required: traces in Sentry with model calls, tool calls and token usage; Sentry screenshots that back up the write-up; a brief write-up; a demo (video or working link).
- Post template sections: What I Built, Demo, Code, How I Traced My Agent with Sentry, What the Traces Showed, Traces and Screenshots, Bonus (optional: Conversations, broken tool calls, wasted tokens).
- Tags: `#sentrychallenge` (required), `#devchallenge`.
- Rules: any reused non-trivial code must be credited. One entry per person.
- Challenge page: https://dev.to/challenges/sentry-2026-12-02

### My winning angle (keep this in mind in every phase)
1. **An agent whose goal is to deceive, judged by real humans.** Its success metric is "did people believe it was human?"
2. **"Which message gave it away?"**: humans label the exact bot message that exposed it. I tag that message's agent span with `bot.gave_away = true`, then compare give-away turns with normal turns in Sentry (latency, tokens, tools used or skipped, suspicion score). This is human-labelled evidence on traces.
3. **Versions as Sentry environments/releases** (`v1`, `v2`, …) so I can show before-and-after numbers.
4. **Two data sources, always labelled:** real games with friends (`live`) and simulated games where LLM agents play the humans (`bench`).

---

## 4. Tech stack

| Part | Choice |
|---|---|
| Backend | Python 3.11+, FastAPI, WebSockets, asyncio |
| Frontend | A simple page served by FastAPI: HTML + vanilla JS + Tailwind (CDN). Clean and mobile-friendly, because it will appear in the demo video. |
| LLM | Google Gemini Flash-class model via the official `google-genai` SDK (free tier for development). Check https://ai.google.dev for the current model ID. Put the model behind a small provider interface so an open-weight model (for example via Ollama) can be swapped in later. |
| Tracing | Sentry Python SDK **3.x** with Agent Tracing. Use **manual instrumentation** for full control: https://docs.sentry.io/platforms/python/agent-tracing/manual-instrumentation/ and https://docs.sentry.io/platforms/python/agent-tracing/ |
| Storage | In-memory game state for the MVP; JSONL/CSV files for game results and metrics |
| Tests | pytest (especially for the game state machine) |
| Config | `.env` file (never committed): `SENTRY_DSN`, `GEMINI_API_KEY`, `APP_ENV`, `BOT_VERSION` |

If you think a different choice is clearly better, explain why and ask me before changing it.

---

## 5. Learning Mode rules (very important)

Follow these in every phase:

1. **Plan first.** Before writing code in a phase, explain in plain English: what we'll build, the files involved, and the key concepts. Wait for my "OK".
2. **Teach the concepts.** For each new concept (for example WebSockets, asyncio, the agent loop, function calling, spans and traces), give a short explanation with a tiny example *before* using it.
3. **Small steps.** Build one small piece at a time. After each piece, show me how to run or test it and what I should see.
4. **"Your turn" exercises.** In every phase, leave 1–2 small, well-defined parts for me to write myself (mark them `# TODO(you):` with clear hints). Review my code when I say it's done. Don't write those parts for me unless I ask.
5. **Explain the why.** Add short comments only where the reason isn't obvious. Prefer clear names over comments.
6. **Check understanding.** At the end of each phase, ask me 3 short questions about what we built. If I get one wrong, explain it again.
7. **Commit as we go.** Use small git commits with clear messages. Create a branch per phase. Never commit `.env` or secrets; check `.gitignore` first.
8. **Phase gate.** At the end of each phase, give a summary (what was built, what I learned, how to run it) and **stop**. Don't start the next phase until I say so.
9. **Honesty rule.** Never invent or plant results. Don't add artificial bugs to "find later". v1 must be a genuine, reasonable first version. All numbers in the post must come from real Sentry data and real games.
10. **Keep a learning log.** Maintain `docs/LEARNING_LOG.md`: one short section per phase with the concepts, mistakes I made, and what fixed them. This will also help me write the DEV post.

---

## 6. Phases

### Phase 0 — Setup and foundations (target: 11 Dec)
- Project structure, virtual environment, `requirements.txt`, `.gitignore`, `.env.example`, README skeleton.
- Help me create a Sentry account (free Developer plan includes Agent Tracing) and a Python project, and get the DSN.
- Help me get a Gemini API key.
- A "hello" script that makes one Gemini call and one Sentry test event, to prove both work.
- **Teach me:** what a trace, a span and a transaction are; what "observability" means for AI agents; why token counts and latency matter.

Suggested structure (adjust if needed, but explain):
```
whos-the-bot/
  app/
    main.py            # FastAPI app, routes, websocket endpoint
    game/              # rooms, state machine, rules, timers
    bot/               # agent loop, persona, tools, humanizer
    llm/               # provider interface (Gemini now, open-weight later)
    tracing/           # Sentry setup and span helpers
  static/              # index.html, app.js
  sim/                 # simulated player agents + bench runner
  analysis/            # metrics scripts (CSV outputs)
  tests/
  docs/                # LEARNING_LOG.md, SPAN_MAP.md, POST_DRAFT.md
```

### Phase 1 — Playable game, no AI yet (target: 12–13 Dec)
- Rooms with a join code, 6 seats, nicknames and avatars.
- WebSocket events for joining, chat, phase changes with end times, votes, results, game end.
- A **game state machine** (lobby → prompt → mini-game → discussion → vote → result → … → game over) with server-side timers. Unit-test it.
- Private voting (nobody sees others' votes), elimination, win conditions, final reveal.
- After the bot is caught: the "Which message gave it away?" screen. Save each answer with the game ID, the message ID and the player.
- A placeholder "dummy bot" that sends simple fixed messages, so the game is testable before the AI exists.
- A clean UI: lobby, game room (chat, phase, countdown), vote screen, result screen, gave-away screen, final reveal.
- Save each finished game to `data/games.jsonl` (game ID, version, environment, rounds, who was eliminated when, whether the bot was caught and in which round, gave-away labels).
- **Teach me:** WebSockets vs HTTP, asyncio tasks and timers, why the server (not the browser) must own game state, state machines.
- **Your turn:** I write the vote-counting and tie-break function, plus its tests.

### Phase 2 — The bot agent, version 1 (target: 14–15 Dec)
- The bot joins through the same game logic as a human player (same events), so the server treats it like any player.
- **Agent loop with function calling.** Tools:
  - `get_game_state` — phase, round, who's still in, recent messages
  - `get_suspicion` — accusations and votes aimed at the bot so far
  - `recall_persona_facts` — what the bot has already said about itself
  - `cast_vote` — submit its vote during the vote phase
- **Persona:** 2–3 personas (for example "2nd-year student from Galle, casual, mixes Sinhala and English"). One is picked per game.
- **Humanizer:** realistic typing delays, short messages, lowercase, sometimes stays quiet. Make delays configurable.
- **Safety:** never admit to being an AI; a simple filter so it never sends offensive content.
- v1 should be a sensible, straightforward first version: for example, it sends recent chat history in the prompt and decides when to speak with a simple rule. Don't over-optimise. We improve based on what the traces show.
- **Teach me:** how LLM function calling works, the agent loop (think → call tools → respond), prompt design for personas, why agents need memory.
- **Your turn:** I write one tool (`get_suspicion`) and one persona prompt.

### Phase 3 — Sentry Agent Tracing (target: 16 Dec)
Read the Sentry docs linked above before coding and follow them exactly (span ops, names, required attributes, JSON-string rules).
- `sentry_sdk.init` with `environment` (`live` or `bench`) and `release` (`whos-the-bot@v1`, …).
- **Span hierarchy per bot turn:** one `gen_ai.invoke_agent` span ("invoke_agent Who's the Bot"), with `gen_ai.chat` children for every model call and `gen_ai.execute_tool` children for every tool call. Model and tool spans are siblings: end the model span before running the tool.
- Record on chat spans: model name, provider, input and output token counts (from the API response), and messages only where privacy allows.
- **One Conversation per game:** set the conversation ID to the game ID so the whole game appears in Sentry's Conversations view.
- **Custom attributes** (set when the span starts where possible): `game.id`, `game.round`, `game.phase`, `bot.persona`, `bot.suspicion`, `bot.version`, `bot.typing_delay_ms`, `bot.message_id`.
- When a gave-away label arrives, record it so it can be linked to that message's span: add `bot.gave_away = true` to the turn where possible, or log a linked event with the same `bot.message_id`. Explain the trade-offs and pick the approach that will be easiest to query in Sentry.
- **Privacy:** players use nicknames only; tell players chat is recorded for the experiment; don't send personal information. Explain Sentry's data collection settings.
- Write `docs/SPAN_MAP.md`: a diagram of the span tree and a table of every attribute and what it means.
- Show me where to find the data in **Dashboards → AI Agents** (Overview, Models, Tools), the **AI Spans** view, and the **Conversations** view.
- **Teach me:** distributed tracing basics, span attributes, sampling, how Sentry calculates cost from model + tokens.
- **Your turn:** I add the custom attributes to the tool spans myself.

### Phase 4 — Simulated players and the bench (target: 17 Dec)
- Simulated "human" players: LLM agents with varied personalities that chat naturally and vote for whoever seems most like a bot. They must not know who the bot is.
- A headless bench runner: `python -m sim.run --games 30 --version v1` runs full games without the UI, with `environment=bench`.
- A metrics script that reads `data/games.jsonl` and writes CSV and a short console summary: bot survival rate, round caught, reply latency (p50/p95), tokens per game, estimated cost per game, tool usage counts, gave-away stats (live games only).
- Keep the bench affordable: small game count first, and stay within free-tier rate limits (add backoff and retry).
- A short **playbook for live games** with friends: how to host, what to tell players (including consent), and how to make sure each game is tagged `live` with the right version.
- **Teach me:** why simulated data is useful but different from human data, and how to report both honestly.

### Phase 5 — Analyse the traces and build v2 (target: 18–23 Dec)
- I'll run at least 10 live games and 30+ bench games on v1.
- Then help me **analyse** them. I look at Sentry and share what I see (screenshots or numbers); you help me interpret and form hypotheses. Use the Sentry UI views and, where helpful, export data for the metrics script.
- For each problem the traces actually show: one fix per commit or PR, with a clear message. Possible areas (only if the data shows them): response timing, token growth from long prompts, skipped or slow tool calls, persona contradictions, voting behaviour.
- Release **v2** (new Sentry release), rerun the same number of games, compare with v1 in a table.
- If time allows and v2 is clearly better, try a v3 or compare an open-weight model.
- Update `docs/LEARNING_LOG.md` with each finding: trace evidence → hypothesis → fix → result.
- **Honesty rule applies:** if a fix didn't help, we report that too.

### Phase 6 — Submission (target: 24–26 Dec)
- README: what it is, how to run it, the architecture, the span map, how to reproduce the numbers (exact commands), credits for any reused code, and the privacy note.
- `docs/POST_DRAFT.md`: a DEV post draft following the official template sections, with **placeholders** for real numbers and screenshots. Suggested shape:
  1. A one-line hook based on my most surprising real finding.
  2. What I Built (purpose, audience, model and harness).
  3. Demo (video link; optionally a playable link with instructions).
  4. Code (repo link).
  5. How I Traced My Agent with Sentry (span map + short code snippet).
  6. What the Traces Showed: 2–3 short stories, each "trace → what it showed → fix → result", with a v1 vs v2 table.
  7. Traces and Screenshots (each placed next to the claim it supports).
  8. Bonus: Conversations, broken tool calls, wasted tokens.
  9. What didn't work / open problems.
- A screenshot checklist: AI Agents dashboard, a full trace waterfall for one bot turn, a give-away turn vs a normal turn, a Conversation view of one game, the v1 vs v2 comparison.
- A 2-minute demo video script: a real game → the bot gets caught → "which message gave it away?" → the same game in Sentry Conversations → the fix → v2 results.
- Final checks: no secrets in git history, repo public, all numbers match Sentry, tags `#sentrychallenge #devchallenge`, publish by **26 Dec**.

---

## 7. General rules for you, Claude Code
- Keep the code simple and readable. Prefer a working small feature over a big unfinished one.
- Ask me before adding new dependencies or big architectural changes.
- Run tests and the app after changes; tell me exactly what you ran and what happened.
- If you're unsure about a Sentry or Gemini API detail, check the official docs instead of guessing, and tell me which page you used.
- Remind me of the deadline if we fall behind the phase targets, and suggest what to cut.
- Never put real secrets in code, logs, commits or screenshots.
