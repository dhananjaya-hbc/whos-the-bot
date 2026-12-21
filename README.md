# Who's the Bot?

A social deduction game: six players in a chat room, five humans and one AI agent pretending to be human. Each round everyone answers a prompt, plays a quick mini-game, discusses, then votes in private for who they think the bot is.

Built for the [DEV × Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02). The bot agent is traced with Sentry Agent Tracing, and players' "Which message gave it away?" answers are linked to the bot's traces.

> Work in progress. Sections marked _TBD_ are filled in as each phase is built.

## Quick start

Requires Python 3.11+ (developed on 3.13).

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then fill in SENTRY_DSN and GEMINI_API_KEY
python scripts/hello.py     # smoke test: one Gemini call + one Sentry trace
uvicorn app.main:app --reload   # then open http://localhost:8000
pytest -q                   # run the tests
```

### Testing alone

A real game needs 5 humans. To play alone, set `SIM_PLAYERS=4` in `.env`: every new room gets 4 scripted players, and you take the fifth seat (set `APP_ENV=solo` so these games count). For testing with two browser tabs instead, set:

```
MIN_HUMANS=2
PHASE_TIME_SCALE=0.25   # phases run 4x faster
```

Open the second player in a **new** tab (not "Duplicate Tab", which copies the first tab's player). Every saved game records both settings, so test games can be filtered out of the results.

Finished games are appended to `data/games.jsonl`.

## Architecture

The game rules are plain synchronous Python with no timers or networking (`app/game/engine.py`), so they're easy to test. A `Room` (`app/game/room.py`) wraps one game with asyncio phase timers, the players' WebSocket connections, and the bot. Humans and the bot act through the same `Room.act` path. The browser only ever receives `view_for(game, player)`, which hides the bot's identity and other players' votes until the game ends.

```
browser ──WebSocket──▶ app/main.py ──▶ Room.act ──▶ engine (rules)
                                         ▲    │
                        bot (dummy/AI) ──┘    └──▶ broadcast each player's view
```

| Folder | What lives there |
|---|---|
| `app/game/` | Rooms, round state machine, rules, timers |
| `app/bot/` | Agent loop, personas, tools, humanizer |
| `app/llm/` | LLM provider interface |
| `app/tracing/` | Sentry setup and span helpers |
| `sim/` | Simulated players and the bench runner |
| `analysis/` | Metrics scripts |
| `docs/` | Learning log, span map, post draft |

## Span map

_TBD_ (see `docs/SPAN_MAP.md`)

## Reproducing the numbers

Every finished game is saved as one JSON line, with the bot's per-turn stats (model calls, tokens, timings, cancelled turns). Real games go to `data/games.jsonl`, bench games to `data/bench/games.jsonl`.

```bash
python -m sim.run --games 20              # bench: 5 scripted players vs the dummy bot (free)
python -m sim.run --games 1 --bot agent   # bench vs the real bot (uses Gemini quota)
python -m analysis.metrics                # summary + analysis/output/games.csv and turns.csv
```

The metrics keep solo/live games (a real person deciding) apart from bench games (scripted guesses), and leave out dummy-bot games, games where the daily Gemini quota ran out, and sped-up games. The summary says how many were left out and why.

## Privacy

Players use anonymous nicknames only. Chat is recorded for the experiment and players are told so before joining. _Details TBD._

## Credits

_TBD_
