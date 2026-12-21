# Span map

How the bot agent is traced in Sentry. Span names, ops and `gen_ai.*` attributes follow Sentry's [manual agent instrumentation](https://docs.sentry.io/platforms/python/agent-tracing/manual-instrumentation/) (SDK 3.x). Code: `app/tracing/spans.py`, `app/bot/agent.py`.

## Trace per bot turn

Every bot turn is its own trace. Every turn in one game shares `gen_ai.conversation.id = game.id`, so a whole game shows up as one Conversation.

```
invoke_agent Who's the Bot              gen_ai.invoke_agent   one bot turn
├─ chat gemini-3.8-flash                gen_ai.chat           model call 1
├─ execute_tool get_suspicion           gen_ai.execute_tool   tool the model asked for
├─ chat gemini-3.8-flash                gen_ai.chat           model call 2 (sees the tool result)
└─ bot.typing                           bot.humanize          deliberate humanizer delay
```

- The chat span ends **before** its tools run, so model and tool spans are siblings under the agent span.
- At most 2 model calls per turn (`bot.stop_reason = max_steps` if hit). On the last call only `cast_vote` is offered, so the model has to answer.
- If Gemini is overloaded (503/504), the call is retried once when the phase has time left. The failed attempt stays in the trace as a red chat span.
- After a daily-quota error, the rest of the game's turns make no model calls (`bot.stop_reason = quota`, no chat span).
- **v2 overload breaker:** after 2 failed turns in a row, the next 2 turns make no model call (`bot.stop_reason = breaker`), then one call is tried again. After a failed turn there are no retries until a call works.
- **v2 fallback lines:** when the model produced nothing, a prompt turn (or a discussion turn where the bot was mentioned) still sends a short scripted line in the persona's style (`bot.fallback_message = true`).
- **v2 answer deadline:** a prompt turn still waiting on the model 12 s before the phase ends stops waiting (`bot.stop_reason = late`) and sends a fallback line.
- Mini-game turns have a single chat span and no tools. Vote turns usually call `cast_vote`.

## Trace per finished game

Spans can't be edited after they're sent, and players say which message gave the bot away only at the end of the game. So when a game ends, the bot sends one more trace:

```
game_summary Who's the Bot              bot.game_summary      outcome of the game
├─ bot.turn_label                       bot.turn_label        one per message the bot sent
│      ↳ span link → that message's invoke_agent span
└─ bot.turn_label ...
```

Each `bot.turn_label` carries `bot.gave_away` and a copy of its turn's numbers. In **Explore → Traces**, filter `span.op:bot.turn_label` and group by `bot.gave_away` to compare give-away turns with normal ones in one query.

## Where things are set

| Setting | Value | Set in |
|---|---|---|
| `environment` | `dev`, `live` or `bench` (`APP_ENV`) | `app/tracing/setup.py` |
| `release` | `whos-the-bot@<BOT_VERSION>`, e.g. `whos-the-bot@v1` | `app/tracing/setup.py` |
| `traces_sample_rate` | `1.0` (keep every trace) | `app/tracing/setup.py` |
| `server_name` | `whos-the-bot` (hides the developer's hostname) | `app/tracing/setup.py` |
| Automatic Gemini integration | disabled (it would duplicate our chat spans) | `app/tracing/setup.py` |

## Attributes

### `invoke_agent` (one bot turn)

| Attribute | Meaning |
|---|---|
| `gen_ai.operation.name` | `invoke_agent` |
| `gen_ai.agent.name` | `Who's the Bot` |
| `gen_ai.request.model` | The model the bot uses |
| `gen_ai.conversation.id` | The game ID (set by `sentry_sdk.ai.set_conversation_id`) |
| `gen_ai.usage.input_tokens` / `output_tokens` / `reasoning.output_tokens` / `total_tokens` | Totals over every model call in the turn |
| `gen_ai.output.messages` | The chat message actually sent (after styling), JSON |
| `game.id` | Game ID |
| `game.round` | Round number (1–6) |
| `game.phase` | `prompt`, `minigame`, `discussion` or `vote` |
| `bot.version` | Bot version, e.g. `v1` |
| `bot.persona` | `galle_student`, `colombo_intern` or `kandy_teacher` |
| `bot.trigger` | Why the bot acted: `phase_start`, `mentioned` or `unprompted` |
| `bot.suspicion` | Mentions of the bot by others plus votes against it, at the start of the turn |
| `bot.steps` | Model calls in the turn |
| `bot.stop_reason` | `text` (answered), `max_steps` (gave up), `error` (model failed), `quota` (daily quota used up, no call made after the first failure) `breaker` (v2: skipped because the model kept failing) or `late` (v2: gave up waiting near the phase end) |
| `bot.retries` | Retries after an overloaded model (0 or 1) |
| `bot.tool_calls` / `bot.tool_call_count` | Tools called, in order (JSON) / how many |
| `bot.loop_time_ms` | Time in model and tool calls, without the humanizer's delays |
| `bot.typing_delay_ms` | The humanizer's deliberate typing delay |
| `bot.message_id` | ID of the chat message the turn produced, which joins to the gave-away labels |
| `bot.skipped` | The bot chose to stay quiet |
| `bot.blocked_reason` | The safety filter stopped the message: `ai_admission` or `offensive` |
| `bot.act_error` | The game refused the message, e.g. the phase ended while "typing" |
| `bot.fallback_vote` | The model didn't vote, so the bot voted at random |
| `bot.fallback_message` | v2: the model failed, so the bot sent a scripted line in its persona's style |
| `bot.minigame_answers` | The bot's yes/no answers (JSON) |
| `bot.cancelled` | The phase ended mid-turn (normal game flow, not an error) |
| `error.type` | On failure: the exception class, e.g. `ServerError` |

### `chat` (one model call)

| Attribute | Meaning |
|---|---|
| `gen_ai.operation.name` | `chat` |
| `gen_ai.provider.name` | `gcp.gemini` (matches Sentry's own Gemini integration, for cost lookup) |
| `gen_ai.request.model` / `gen_ai.response.model` | Model asked for / model that answered |
| `gen_ai.system_instructions` | System prompt: rules plus persona (plain string) |
| `gen_ai.input.messages` | Conversation sent to the model, in `{role, parts}` format (JSON) |
| `gen_ai.output.messages` | The model's reply: text and/or tool calls (JSON) |
| `gen_ai.tool.definitions` | Tools offered to the model (JSON) |
| `gen_ai.usage.input_tokens` | Prompt tokens |
| `gen_ai.usage.output_tokens` | Output tokens, **including** reasoning tokens |
| `gen_ai.usage.reasoning.output_tokens` | Hidden "thinking" tokens |
| `gen_ai.usage.total_tokens` | Total as reported by Gemini |
| `gen_ai.response.finish_reasons` | e.g. `["STOP"]` (JSON) |
| `gen_ai.response.id` | Gemini's response ID |
| `error.type` | On failure, e.g. `ServerError` (Gemini 503/504) or `TimeoutError` |

### `execute_tool` (one tool call)

| Attribute | Meaning |
|---|---|
| `gen_ai.operation.name` | `execute_tool` |
| `gen_ai.tool.name` | `get_game_state`, `get_suspicion`, `recall_persona_facts` or `cast_vote` |
| `gen_ai.tool.description` | The description the model saw |
| `gen_ai.tool.call.id` | Gemini's ID for the call |
| `gen_ai.tool.call.arguments` | Arguments (JSON) |
| `gen_ai.tool.call.result` | What the tool returned (JSON). The span status is `error` if it returned an error |
| `game.id`, `game.round`, `game.phase`, `bot.version` | Same as the agent span, so tool calls can be filtered the same way |

### `bot.typing` (humanizer delay)

| Attribute | Meaning |
|---|---|
| `bot.typing_delay_ms` | How long the bot "typed" before sending |

### `bot.game_summary` and `bot.turn_label`

| Attribute | On | Meaning |
|---|---|---|
| `game.id`, `bot.version`, `bot.persona` | both | As above |
| `game.winner` | both | `humans` or `bot` |
| `game.rounds` | both | Rounds played |
| `game.bot_caught` / `game.caught_round` | both | Whether and when the bot was voted out |
| `game.real_humans` / `game.sim_players` | both | Real people and scripted players in the game (a `solo` game is 1 + 4) |
| `game.gave_away_answers` / `game.gave_away_guesses` | both | Real people's answers to "Which message gave it away?" / how many said "just a guess" |
| `bot.message_id` | label | The bot message this label is about |
| `bot.gave_away` | label | **True if at least one real person picked this message** (scripted players never count) |
| `bot.gave_away_votes` | label | How many real people picked it |
| `bot.gave_away_sim_votes` | label | How many scripted players picked it (kept apart, not a human label) |
| `game.round`, `game.phase`, `bot.trigger`, `bot.suspicion` | label | Copied from the turn |
| `bot.loop_time_ms`, `bot.typing_delay_ms` | label | Copied from the turn |
| `bot.reply_time_ms` | label | `loop_time_ms + typing_delay_ms`: how long players waited |
| `bot.steps`, `bot.tool_calls`, `bot.tool_call_count` | label | Copied from the turn |
| `gen_ai.usage.*` | label | The turn's token totals |
| span link | label | Points to the turn's `invoke_agent` span (`sentry.link.type = labelled_turn`) |

## Privacy

- Players only have random animal nicknames, assigned by the server. The home page tells players chat is recorded for the experiment.
- Chat text appears in `gen_ai.input.messages` and `gen_ai.output.messages`. Sentry's `data_collection` setting only filters *automatic* instrumentation; anything we attach by hand is our responsibility.
- `server_name` is fixed to `whos-the-bot`, so the developer's hostname never reaches Sentry.
- No IP addresses or real names are recorded: `send_default_pii` is off by default.
