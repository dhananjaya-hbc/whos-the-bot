# Playing a real game alone

This replaces the "live games with friends" playbook in the brief. There are no friends available to play, so each real game is **one real person plus 4 scripted players** against the bot. These games are saved with `environment = "solo"`.

## Why solo games count as real data

The scripted players (`sim/players.py`) fill the seats so a game can run. **The one real person is the detective that matters:**

- Their chat messages are what the bot has to blend in with.
- Their vote is a real judgement.
- Their answer to "Which message gave it away?" is the only gave-away label that counts. Picks made by scripted players are saved with `by_sim: true`, are counted apart in Sentry (`bot.gave_away_sim_votes`), and the metrics leave them out.

**Limits to state in the write-up:**
- There is one real person per game, and it is always the same person.
- The scripted players' votes still affect who is voted out, and they guess mostly at random.
- So "the bot survived" partly measures the scripted players. The strongest evidence is the **real person's vote and gave-away pick**, together with the bot's traces.

## Setup (once)

In `.env`:

```
APP_ENV=solo          # this game counts
BOT_KIND=agent        # the real Gemini bot
BOT_VERSION=v1        # v2 after the trace-driven fixes
MIN_HUMANS=5
PHASE_TIME_SCALE=1    # full speed: Gemini needs the time
SIM_PLAYERS=4
```

For a free test with no Gemini calls, use `APP_ENV=dev` and `BOT_KIND=dummy` instead. Dev and dummy games are never counted.

## Before each game

1. **Check the quota.** The free tier allows 20 Gemini requests a day, and it resets at 1:30 PM Sri Lanka time. A game uses about 15–25, so **play one real game a day**, right after the reset.
2. Start the server: `.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000`.
3. Open the game on **one device only**: `http://localhost:8000` on the laptop, or `http://<laptop IP>:8000` on the phone or tablet (same Wi-Fi or hotspot).
   - Joining from a second device makes you two players, and you'd know both are human. That isn't a real game, so keep extra devices for dummy tests.

## During the game

Play as you would with strangers:
- Answer prompts in your own style.
- Accuse whoever seems off and vote honestly.
- **Don't look at the terminal or Sentry while playing.** The logs give away which seat is the bot.

At the end, answer **"Which message gave it away?"** honestly. If nothing gave it away, pick "Nothing".

## After the game

1. `python -m analysis.metrics`: check the game was counted. If it says "daily quota ran out mid-game", the game is left out. Note it in the log and try again tomorrow.
2. Open the game in Sentry (search `game.id`) and look at the turns: slow, cancelled or failed turns, and the gave-away label.
3. Write 3–5 lines in `docs/LEARNING_LOG.md`:
   - who won;
   - what gave the bot away, or why it survived;
   - one thing the traces showed.

## Plan

| Bot version | Games | When |
|---|---|---|
| v1 | 3 solo games | 20–22 Dec |
| v2 (fixes from v1 traces) | 3 solo games | 23–25 Dec |
| Write-up and demo | | 26 Dec (publish) |

Six games are few, so the write-up reports them as case studies with traces, not as statistics.
