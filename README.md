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
```

## Architecture

_TBD_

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

_TBD_

## Privacy

Players use anonymous nicknames only. Chat is recorded for the experiment and players are told so before joining. _Details TBD._

## Credits

_TBD_
