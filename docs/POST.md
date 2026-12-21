---
title: I hid a Gemini bot in a group chat game. Sentry showed me it wasn't bad at being human, it was just late.
published: false
tags: sentrychallenge, devchallenge, ai, python
---

*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02).*

I'm an IT undergrad at the University of Moratuwa. Most agent demos I've seen end with "and it worked". I wanted an agent where a person decides if it worked. So I put one in a game where its only job is to not get caught.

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

{% embed https://youtu.be/XpjQELw0q-M %}

This is the full recorded game from 21 Dec: me plus 4 scripted players against the bot, at normal speed.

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

![Sentry trace of one bot turn: a Gemini call, a recall_persona_facts tool call, a second Gemini call, then the typing delay](UPLOAD:1-bot-turn.png)
*One bot turn, 8.2 s: Gemini thinks (3.1 s), the bot calls `recall_persona_facts` (0.05 ms), Gemini answers (2.7 s), then the bot "types" (2.3 s).*

![Sentry Conversation view of the recorded game: 20 LLM calls, 0 tokens, 22 errors, with the chat the bot received](UPLOAD:2-conversation.png)
*The recorded game as one Sentry Conversation: 20 LLM calls, 0 tokens back. The bot received every message, including "Silver Monkey took ages to answer", and never replied.*

## How it performs

These are from my Sentry project: every `gemini-3.8-flash` call from games up to 20 Dec (two setup smoke tests on another model left out):

| | |
|---|---|
| Model calls | 23 |
| Model call latency | **median 9.6 s, average 10.8 s, worst 35.2 s** |
| Longest single bot turn | 44.5 s (Gemini plus typing) |
| Tokens per finished bot turn | about 630 (5,665 over 9 turns) |
| Cost per game | **$0.0013 to $0.0058** |

The recorded game on 21 Dec looks very different. I come back to it below.

Cost was never the problem. A whole game costs less than one cent. **Time was the problem**, and on the free tier, the **number of requests** was too.

![Sentry AI Agents Overview over 14 days: agent runs, estimated cost, duration, LLM calls by model, tokens used and tool calls](UPLOAD:3-agents-dashboard.png)
*Sentry's AI Agents dashboard over 14 days. The two `gemini-4-hydrogen` calls are setup smoke tests, left out of the numbers above.*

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

### 5. The recorded game: the bot lost without saying a word

On 21 Dec I played the game in the demo video, at full speed, right after my quota reset. Humans won in round 4. Then I opened the traces and found that the bot never sent a single message. Not one, in four rounds.

| Game `2b384376` | |
|---|---|
| Gemini requests | **20**. The last one was refused: daily quota used up (3 more had gone to a false start a few minutes earlier) |
| Tokens that came back | **0** |
| Errors | 14 × `503 UNAVAILABLE` (model overloaded), 1 × `429 RESOURCE_EXHAUSTED` (quota) |
| Cut off by the phase timer | 5 |
| Retries | 6 |
| Quota ran out | round 3. Round 4 ran on fallbacks only. |

(Sentry Issues shows fewer 503 events than this, because it records one event per failed turn. The trace has a span for every single call, retries included.)

Gemini's free tier was overloaded for the whole game. Most failed calls took 23 to 30 seconds to fail, so each one ate half a phase. My fallbacks did their job: the bot still guessed the rapid-fire answers and still voted. But nothing covered the chat, so it sat in silence while everyone else answered "best kottu place in your city?".

The scripted players noticed ("Silver Monkey took ages to answer") and voted it out. I didn't. I voted for two other players. At the end I answered "which message gave it away?" with **nothing**, which was right, because there was no message.

Two things in that trace were my fault, not Gemini's:

- **My retries made it worse.** 6 of the 20 requests were retries against a model that had just failed. A retry is a good idea for one random 503. When every call is failing, it just burns quota twice as fast.
- **A silent bot is a dead giveaway.** I had a fallback for the vote, because a bot that never votes stands out. I didn't think about a bot that never talks.

![Sentry Issues: ModelOverloaded 503, ReadTimeout, QuotaExceeded 429 and ServerError](UPLOAD:4-issues.png)
*Every way Gemini failed, grouped by Sentry Issues: overloaded (503), timeout, daily quota (429).*

![Sentry trace of the bot's round 2 turn: a Gemini call fails after 2.65 s, the retry hangs for 28.84 s and fails, no message sent](UPLOAD:5-failed-turn.png)
*Round 2 of the recorded game. The first call failed in 2.65 s, the bot waited 3 s and retried, and the retry hung for 28.8 s before failing too. 34.5 s gone and nothing said.*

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
| **v2:** retries burned quota on a model that was down | **Overload breaker.** After 2 failed turns in a row, the next 2 turns make no call (`bot.stop_reason = breaker`), then one call is tried again. No retries after a failed turn until a call works. |
| **v2:** the bot went silent | **Fallback lines.** If the model fails on a prompt, or when someone mentions the bot in the discussion, it sends a short line in its persona's style ("Hard to say..", "ela why me"). Marked `bot.fallback_message = true`, so the trace never pretends Gemini wrote it. |
| **v2:** prompt turns still waiting when the timer ran out | **Answer deadline.** If Gemini hasn't answered the prompt 12 seconds before the phase ends, the bot stops waiting and sends a fallback line (`bot.stop_reason = late`). |

In the next full game, the minigame and vote calls both hit 503s. **The fallbacks worked**: the bot still answered the minigame, still voted, and the trace showed `bot.fallback_vote = true`. The whole game used 4 requests.

For v2 I replayed the 21 Dec turn outcomes through the new rules, turn by turn. By the end of round 3 the bot would have used **8 requests instead of 20**. It would have answered all three prompts and replied when it was accused, with fallback lines, because Gemini still wouldn't have answered. That's a replay, not a live game: my quota was gone for the day. Both fixes are covered by tests with a fake model, and v2 runs as its own release (`whos-the-bot@v2`) in Sentry, so the next real game can be compared with v1 side by side.

<!-- TODO(you, optional): if you play a v2 game later, add 2-3 lines here on what happened -->

## Bonus

- **Conversations:** every game is one conversation (`gen_ai.conversation.id = game.id`), so I can replay the bot's side of a full game in order.
- **Broken tool calls:** a tool call with bad arguments returns an error to the model and marks the `execute_tool` span as `error`, so it stands out in the waterfall.
- **Wasted requests:** before the recorded game, 12 requests went to turns that were cut off, with 0 tokens back. In the recorded game, all 20 requests came back with 0 tokens, and 6 of them were my own retries. On a request-limited free tier that's the waste that matters, and `bot.cancelled`, `bot.retries` and `bot.stop_reason` made each one a one-line query.
- **Human labels on traces:** the "which message gave it away?" answers are span-linked to the turn that wrote the message. I haven't seen that done anywhere else.

## Honest limits

I had no friends free to play during the challenge, so real games are **me plus 4 scripted players**. The scripted players exist to fill seats. Only my vote and my "gave it away" pick count as labels, and the scripted ones are tagged and kept apart in both the game records and Sentry. With a handful of games, these are case studies backed by traces, not statistics.

## What I learned

What surprised me most: the bot didn't get caught for being clever or for being weird. It got caught for being quiet. I sat in a chat with a player who said nothing for four rounds and still voted for two humans. Before this I thought the hard part of a human-like agent was the writing. The traces showed me the hard part was showing up on time.

The other lesson: test with the real thing early. All my tests passed while every bot turn was stuck inside one 47-second trace. One real game in a browser showed it straight away.

---

*I built this with help from an AI coding assistant (Claude), which also helped draft this post. Every number here comes from my own Sentry project, and I checked each one.*
