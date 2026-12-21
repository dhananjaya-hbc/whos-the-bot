# Who's the Bot?

A party game in an anonymous group chat. Six masked players: five humans and one Gemini agent pretending to be human. Each round everyone answers a question, plays a quick yes/no round, discusses, then votes in secret for who they think the bot is. After the bot is caught, every human answers **"Which message gave it away?"**, and that answer is linked to the Sentry trace of the turn that wrote the message.

Built for the [DEV × Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02).

- **Demo video:** https://youtu.be/XpjQELw0q-M

![Sentry trace of the bot's round 2 turn: a Gemini call fails after 2.65 s, the retry hangs for 28.84 s and fails, no message sent](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/n8hc4mqqirnpbl1dms0j.png)
*One bot turn in Sentry: Gemini overloaded, a retry that hung for 28.8 s, and no message sent. The bot lost that game without saying a word.*

## What the traces showed

| Finding | Fix |
|---|---|
| Every bot turn was nested inside one 47-second WebSocket trace | Each turn starts its own trace (`parent_span=None`), with a test that reproduces the bug |
| More than half of the bot's turns were cut off by the phase timer before Gemini answered | Full-speed games; cut-off turns are marked `bot.cancelled`, not errors |
| Gemini's free tier allows 20 requests a day, and the limit was hit mid-game | At most 2 model calls per turn; after a daily-quota error the bot stops calling Gemini and plays on fallbacks |
| In the recorded game every call failed (503), and retries spent 6 of the 20 requests | **v2:** an overload breaker that skips calls after 2 failed turns in a row |
| The bot never said a word, and the silence got it caught | **v2:** short fallback lines in the persona's style, and an answer deadline 12 s before the phase ends |

## How the bot is traced

Every bot turn is its own trace. All turns in a game share `gen_ai.conversation.id = game.id`, so a whole game is one Conversation in Sentry.

```
invoke_agent Who's the Bot        gen_ai.invoke_agent   one bot turn
├─ chat gemini-3.8-flash          gen_ai.chat           model call
├─ execute_tool get_suspicion     gen_ai.execute_tool   tool the model asked for
├─ chat gemini-3.8-flash          gen_ai.chat           model call (sees the tool result)
└─ bot.typing                     bot.humanize          deliberate typing delay
```

When a game ends, a `bot.game_summary` trace adds one `bot.turn_label` per bot message, span-linked to the turn that wrote it and marked with `bot.gave_away`. Every span, attribute and setting is listed in [docs/SPAN_MAP.md](docs/SPAN_MAP.md).

## Quick start

Requires Python 3.11+ (developed on 3.13), a [Gemini API key](https://aistudio.google.com/apikey) (the free tier works) and a Sentry project DSN.

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then fill in SENTRY_DSN and GEMINI_API_KEY
python scripts/hello.py     # smoke test: one Gemini call + one Sentry trace
uvicorn app.main:app --host 0.0.0.0 --port 8000   # then open http://localhost:8000
pytest -q                   # run the tests (no API calls: they use a fake model)
```

To try the game without spending any Gemini quota, set `BOT_KIND=dummy` in `.env`: the bot posts fixed lines instead.

### Playing alone

A game needs 5 humans. To play alone, set `SIM_PLAYERS=4` in `.env`. Every new room gets 4 scripted players (`sim/players.py`) and you take the fifth seat. Set `APP_ENV=solo` so these games count as real data. The scripted players are marked in game records and in Sentry, and only real people's "gave it away" answers count as labels. See [docs/SOLO_TESTING.md](docs/SOLO_TESTING.md).

To join from a phone on the same network, open `http://<your computer's IP>:8000`.

### Settings

| Setting | Meaning |
|---|---|
| `APP_ENV` | `solo`, `live` or `bench` for data that counts, `dev` while building. Sent to Sentry as the environment. |
| `BOT_VERSION` | Sentry release, e.g. `v2` → `whos-the-bot@v2` |
| `BOT_KIND` | `agent` (Gemini) or `dummy` (fixed lines, free) |
| `MIN_HUMANS` | Humans needed to start (5 for real games) |
| `PHASE_TIME_SCALE` | Multiplies every phase length. Keep `1` for real games: Gemini needs the time. |
| `SIM_PLAYERS` | Scripted players added to each room (0 to 4) |

## Reproducing the numbers

Every finished game is saved as one JSON line with the bot's per-turn stats (model calls, tokens, timings, cancelled turns). Real games go to `data/games.jsonl`, bench games to `data/bench/games.jsonl`.

```bash
python -m sim.run --games 20              # bench: 5 scripted players vs the dummy bot (free)
python -m sim.run --games 1 --bot agent   # bench vs the real bot (uses Gemini quota)
python -m analysis.metrics                # summary + analysis/output/games.csv and turns.csv
```

The metrics keep solo/live games (a real person deciding) apart from bench games (scripted guesses), and leave out dummy-bot games, games where the daily Gemini quota ran out, and sped-up games. The summary says how many were left out and why.

## Architecture

```mermaid
flowchart LR
  subgraph players["Players"]
    browser["Browser<br/>laptop or phone"]
    sims["Scripted players<br/>sim/players.py"]
  end

  subgraph server["FastAPI server"]
    ws["WebSocket<br/>one per player"]
    room["Room<br/>phase timers, broadcast"]
    engine["Game engine<br/>rules and votes"]
    bot["Bot agent<br/>app/bot/agent.py"]
    records[("Game records<br/>data/games.jsonl")]
  end

  gemini["Gemini API<br/>gemini-3.8-flash"]
  sentry["Sentry<br/>traces, Issues, Conversations"]
  metrics["Metrics<br/>analysis/metrics.py"]

  browser <-->|"actions and views"| ws
  ws -->|"Room.act"| room
  sims -->|"Room.act"| room
  bot -->|"Room.act"| room
  room --> engine
  room -->|"view_for each player"| ws
  bot <-->|"model calls and tool calls"| gemini
  bot -.->|"spans"| sentry
  room -->|"game over"| records
  records --> metrics
```

The game rules are plain synchronous Python with no timers or networking (`app/game/engine.py`), so they're easy to test. A `Room` (`app/game/room.py`) wraps one game with asyncio phase timers, the players' WebSocket connections and the bot. Humans, scripted players and the bot all act through the same `Room.act` path, so the bot can't do anything a player couldn't. The browser only ever receives `view_for(game, player)`, which hides the bot's identity and other players' votes until the game ends.

### One bot turn

```mermaid
sequenceDiagram
  participant Room
  participant Bot as Bot agent
  participant Gemini
  participant Sentry

  Room->>Bot: a phase starts (prompt, minigame, discussion or vote)
  Note over Bot,Sentry: invoke_agent span opens
  Bot->>Gemini: chat with the game state and recent messages
  Gemini-->>Bot: tool call, for example get_suspicion
  Note over Bot: execute_tool span
  Bot->>Gemini: chat with the tool result
  Gemini-->>Bot: the chat message
  Note over Bot: bot.typing span (a human-like delay)
  Bot->>Room: Room.act sends the message or vote
  Note over Bot,Gemini: On a 503, timeout or used-up quota the bot uses a breaker, a fallback line or a fallback vote
  Room-->>Bot: game over
  Bot->>Sentry: game_summary trace, one turn_label per message, linked to its turn
```

| Folder | What lives there |
|---|---|
| `app/game/` | Rooms, round state machine, rules, timers |
| `app/bot/` | Agent loop, personas, tools, humanizer, fallbacks |
| `app/llm/` | LLM provider interface and the Gemini client |
| `app/tracing/` | Sentry setup and span helpers |
| `static/` | The browser client: plain HTML, CSS and JavaScript, hand-drawn SVG masks |
| `sim/` | Scripted players and the bench runner |
| `analysis/` | Metrics script |
| `docs/` | Span map, solo testing guide, learning log |

## Privacy

Players get random animal nicknames and are told before joining that chat is recorded for an experiment on AI agents. The game asks for no personal details. Sentry's `server_name` is fixed to `whos-the-bot`, so the host computer's name never appears in traces.

## Credits

- [Google Gemini](https://ai.google.dev/) (`gemini-3.8-flash`) plays the bot.
- [Sentry](https://sentry.io/) Agent Tracing for every trace in the write-up.
- Fonts: [Bowlby One](https://fonts.google.com/specimen/Bowlby+One) and [Figtree](https://fonts.google.com/specimen/Figtree), via Google Fonts (SIL Open Font License).
- Built with help from an AI coding assistant (Claude).

## License

[MIT](LICENSE)
