---
title: I hid a Gemini bot in a group chat game. Sentry showed me it wasn't bad at being human, it was just late.
published: false
tags: sentrychallenge, devchallenge, ai, python
---

*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02).*

<!-- TODO(you): one or two lines in your own words about why you built this. The real reason, even if it's small. -->

## What I built

**Who's the Bot?** is a party game in an anonymous group chat. Six seats, random animal nicknames. Five players are human. One is a Gemini agent told to act like a normal university student, and nobody knows which seat it's in.

Each round goes like this:

1. **Prompt.** Everyone answers a question in the chat ("best place to eat at 2am?").
2. **Minigame.** Five quick yes/no questions.
3. **Discussion.** Who sounds off?
4. **Vote.** The player with the most votes is out.

The humans win if they vote the bot out. The bot wins if it survives until only two humans are left.

The part I care about most comes after the bot is caught. The game asks every human one more question: **"Which message gave it away?"** That answer gets linked back to the exact Sentry trace of the turn that wrote the message. So people label the agent's failures, and every label points at the trace that explains it.

The stack is small: FastAPI and WebSockets, plain JS, `gemini-3.8-flash` on the free tier, and the Sentry Python SDK 3.x with manual agent spans.

## Demo

<!-- TODO(you): embed the video, e.g. {% embed https://youtu.be/... %} -->

Code: https://github.com/dhananjaya-hbc/whos-the-bot

## How the agent is traced

Every bot turn is **its own trace**. All turns in one game share `gen_ai.conversation.id = game.id`, so a full game shows up as a single Conversation in Sentry.

```
invoke_agent Who's the Bot        gen_ai.invoke_agent   one bot turn
├─ chat gemini-3.8-flash          gen_ai.chat           model call 1
├─ execute_tool get_suspicion     gen_ai.execute_tool   tool the model asked for
├─ chat gemini-3.8-flash          gen_ai.chat           model call 2
└─ bot.typing                     bot.humanize          fake typing delay
```

The bot has three tools: `get_suspicion` (who's been talking about me?), `recall_persona_facts` (what did I already say about myself?) and `cast_vote`. The typing delay is a real child span, so each trace splits the time into "thinking" (Gemini) and "typing" (me making it look human).

On top of the standard `gen_ai.*` attributes, every turn carries game context: `game.round`, `game.phase`, `bot.persona`, `bot.trigger` (did it speak because someone mentioned it?), `bot.suspicion`, `bot.stop_reason` and `bot.cancelled`.

Spans can't be edited after they're sent, and the "which message gave it away?" answer only exists at the end of the game. So when a game ends, the bot sends one more trace:

```
game_summary Who's the Bot        bot.game_summary
├─ bot.turn_label                 one per message the bot sent
│     ↳ span link → the invoke_agent span that wrote it
└─ bot.turn_label ...
```

Each label carries `bot.gave_away` (true or false). In Explore I can filter `span.op:bot.turn_label`, group by `bot.gave_away`, and compare the turns that got the bot caught with the turns that didn't, in one query.

<!-- SCREENSHOT 1: one bot turn's trace waterfall (chat, execute_tool, chat, bot.typing) -->
<!-- SCREENSHOT 2: the Conversations view of one game -->

## How it performs

These are from my Sentry project, `gemini-3.8-flash`, everything up to 20 Dec:

| | |
|---|---|
| Model calls | 25 |
| Model call latency | **median 7.0 s, average 10.4 s, worst 35.2 s** |
| Longest single bot turn | 44.5 s (Gemini plus typing) |
| Tokens per finished bot turn | about 630 (5,665 over 9 turns) |
| Cost per game | **$0.0013 to $0.0058** |

<!-- TODO after today's game: add a row for the recorded game: turns, requests, tokens, cost -->

Cost was never the problem. A whole game costs less than one cent. **Time was the problem**, and on the free tier, the **number of requests** was too.

<!-- SCREENSHOT 3: AI Agents dashboard (Models tab: latency and tokens) -->

## What went wrong

### 1. All my "separate" turns were one 47-second trace

The first time I played with the bot in a real browser, Sentry showed a single trace, 47 seconds long, with every bot turn nested under the WebSocket connection span. My tests had passed, because tests don't have a WebSocket span.

In SDK 3.x, `start_span` attaches to whatever span is active, and `new_trace()` only resets the propagation context. It doesn't change the parent. The fix was one argument: `parent_span=None` for the turn span. I also wrote a test that reproduces the bug, because I wasn't going to find it twice.

### 2. The bot wasn't bad at being human. It was late.

This is the finding the whole post is named after. Out of 21 bot turns in Sentry:

| Turn outcome | Turns |
|---|---|
| Finished and posted | **4** |
| Failed (Gemini error) | 5 |
| **Cut off when the phase ended** (`bot.cancelled = true`) | **12** |

More than half of the bot's turns never finished. In one game Gemini took **33 seconds** to answer the opening prompt, and my typing delay added 11.7 s more. The phase lasts 60 seconds, so the bot posted last, 45 seconds in.

The message itself was good. Maybe too good:

> **bot:** hotel de pilawoos cheese kottu at 2am hits different fr 😭
> **humans:** "nana", "Ricorn", "bika"

The humans typed one lazy word. The bot wrote a full sentence with a place, a time and an emoji, and it arrived last. It tried harder than anyone else in the chat, and that alone looks suspicious.

### 3. Requests that bought nothing

The 12 cut-off turns all sent a request to Gemini. Sentry recorded **0 tokens** coming back for every one of them. The answer never arrived before the phase ended. On the free tier that hurts, because the limit is a request count, not a token count.

### 4. 20 requests a day

Mid-game, a discussion turn failed and Sentry opened an Issue: **`ClientError: You exceeded your current quota`**, limit 20, model `gemini-3.8-flash`. My terminal only showed a warning line. The Issue gave me the exact quota name and limit. A game was using about 15 requests, so one game a day was all I could afford.

Gemini also returned **503 "high demand"** errors four times (another Issue). Each one left a red `chat` span in the trace.

<!-- SCREENSHOT 4: the quota Issue (WHOS-THE-BOT-3) -->
<!-- SCREENSHOT 5: a trace with a red chat span (503) and bot.fallback_vote = true -->

## How I fixed it

Each fix came from something in a trace.

| What the trace showed | Fix |
|---|---|
| Every turn nested in one trace | Turn spans start with `parent_span=None`, plus a test |
| Turns cut off when the phase ended | Real games run at full speed. Turns that get cut off are marked `bot.cancelled`, not errors, so they don't pollute Issues. |
| 503 overload errors | One retry, but only if the phase has time for another call (`bot.retries`). The failed attempt stays visible as a red span. |
| Bot didn't vote when Gemini failed | Fallback: a random vote, marked `bot.fallback_vote = true` |
| 20 requests a day | At most 2 model calls per turn, one discussion message per round. On the last step only `cast_vote` is offered, so the model has to finish. |
| Quota gone mid-game | After the first daily-quota error the bot stops calling Gemini for that game (`bot.stop_reason = quota`) and plays on fallbacks. One Issue, not ten. |

In the next full game, the minigame and vote calls both hit 503s. **The fallbacks worked**: the bot still answered the minigame, still voted, and the trace showed `bot.fallback_vote = true`. The whole game used 4 requests.

<!-- TODO after today's game: what happened in the recorded game, 3-4 lines. Who won? Which message gave it away? What did its trace show? -->

## Bonus

- **Conversations:** every game is one conversation (`gen_ai.conversation.id = game.id`), so I can replay the bot's side of a full game in order.
- **Broken tool calls:** a tool call with bad arguments returns an error to the model and marks the `execute_tool` span as `error`, so it stands out in the waterfall.
- **Wasted requests:** 12 requests spent on turns that were cut off, 0 tokens back. On a request-limited free tier that's the waste that matters, and the `bot.cancelled` attribute made it a one-line query.
- **Human labels on traces:** the "which message gave it away?" answers are span-linked to the turn that wrote the message. I haven't seen that done anywhere else.

## Honest limits

I had no friends free to play during the challenge, so real games are **me plus 4 scripted players**. The scripted players exist to fill seats. Only my vote and my "gave it away" pick count as labels, and the scripted ones are tagged and kept apart in both the game records and Sentry. With a handful of games, these are case studies backed by traces, not statistics.

## What I learned

<!-- TODO(you): 2-3 lines in your own words. One thing that surprised you. -->

---

*I built this with help from an AI coding assistant (Claude), which also helped draft this post. Every number here comes from my own Sentry project, and I checked each one.*
