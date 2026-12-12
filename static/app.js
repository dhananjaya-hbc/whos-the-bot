// Who's the Bot? browser client.
// The server sends this player's full view of the game after every change;
// the page just draws it. All rules and timers live on the server.

const $ = (id) => document.getElementById(id);

let ws = null;
let state = null;
let myId = null;
let roomCode = null;
let clockOffsetMs = 0; // server clock minus this browser's clock
let renderedMessageCount = -1;

const PHASES = {
  prompt: "💬 Answer the question",
  minigame: "⚡ Rapid fire",
  discussion: "🕵️ Discuss",
  vote: "🗳️ Vote",
  result: "📣 Result",
  gave_away: "🔍 What gave it away?",
  game_over: "🏁 Game over",
};
const CHAT_PHASES = new Set(["prompt", "discussion"]);

// Player text is always escaped before it goes into HTML, so a message like
// <img src=x onerror=...> shows as text instead of running in everyone's browser.
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

// ------------------------------------------------------------ connection

function connect(code) {
  roomCode = code.trim().toUpperCase();
  // sessionStorage is per tab, so two tabs are two players (localStorage would share one id).
  const savedId = sessionStorage.getItem(`player:${roomCode}`);
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  const query = savedId ? `?player_id=${encodeURIComponent(savedId)}` : "";
  ws = new WebSocket(`${scheme}://${location.host}/ws/${roomCode}${query}`);

  ws.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (message.type === "welcome") {
      myId = message.player_id;
      sessionStorage.setItem(`player:${roomCode}`, myId);
      history.replaceState(null, "", `/?room=${roomCode}`);
    } else if (message.type === "state") {
      clockOffsetMs = message.server_time * 1000 - Date.now();
      state = message.state;
      render();
    } else if (message.type === "error") {
      toast(message.message);
    }
  };

  ws.onclose = (event) => {
    if (event.code === 4404 || event.code === 4409) {
      toast(event.reason || "Couldn't join that room.");
      leaveRoom();
    } else if (roomCode && state?.phase !== "game_over") {
      setTimeout(() => roomCode && connect(roomCode), 1500); // dropped: rejoin the same seat
    }
  };
}

function send(action) {
  if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify(action));
}

function leaveRoom() {
  roomCode = null;
  state = null;
  renderedMessageCount = -1;
  ws?.close();
  history.replaceState(null, "", "/");
  show("home");
}

// ------------------------------------------------------------ rendering

function show(screen) {
  for (const id of ["home", "lobby", "game"]) {
    $(id).classList.toggle("hidden", id !== screen);
    $(id).classList.toggle("flex", id === screen);
  }
}

function playersById() {
  return Object.fromEntries(state.players.map((p) => [p.id, p]));
}

function name(player) {
  return player ? `${player.avatar} ${esc(player.nickname)}` : "Someone";
}

function render() {
  if (state.phase === "lobby") {
    show("lobby");
    $("lobby-code").textContent = state.code;
    $("lobby-count").textContent = `${state.humans_joined} of ${state.min_humans} players here`;
    $("start-btn").disabled = state.humans_joined < state.min_humans;
    return;
  }
  show("game");
  renderHeader();
  renderPlayers();
  renderStage();
  renderChat();
}

function renderHeader() {
  const me = playersById()[state.you];
  $("phase-label").textContent = PHASES[state.phase] ?? state.phase;
  $("round-label").textContent = `Round ${state.round} of ${state.max_rounds} · Room ${state.code}`;
  $("me").innerHTML = state.you_alive
    ? `<span class="text-slate-400">You are</span><br><span class="font-semibold">${name(me)}</span>`
    : `<span class="text-slate-400">👻 Eliminated</span><br><span class="font-semibold">spectating</span>`;

  const canChat = state.you_alive && CHAT_PHASES.has(state.phase);
  $("chat-input").disabled = !canChat;
  $("chat-send").disabled = !canChat;
  $("chat-input").placeholder = canChat
    ? "Type like a human…"
    : state.you_alive ? "Chat opens in the answer and discuss phases" : "Spectators can't chat";
}

function renderPlayers() {
  const over = state.phase === "game_over";
  $("players").innerHTML = state.players.map((p) => {
    const classes = [
      "shrink-0 rounded-full px-3 py-1 text-sm",
      p.id === state.you ? "bg-indigo-500/30 ring-1 ring-indigo-400" : "bg-slate-800",
      p.alive ? "" : "opacity-40 line-through",
      over && p.is_bot ? "!bg-rose-500/40 ring-1 ring-rose-400 !opacity-100 !no-underline" : "",
    ].join(" ");
    return `<span class="${classes}">${name(p)}${over && p.is_bot ? " 🤖" : ""}</span>`;
  }).join("");
}

function renderStage() {
  const stage = $("stage");
  const html = {
    prompt: stagePrompt,
    minigame: stageMinigame,
    discussion: stageDiscussion,
    vote: stageVote,
    result: stageResult,
    gave_away: stageGaveAway,
    game_over: stageGameOver,
  }[state.phase]?.() ?? "";
  stage.innerHTML = `<div class="fade-in">${html}</div>`;
}

function stagePrompt() {
  return `
    <p class="text-xs uppercase tracking-widest text-slate-400">Everyone answers</p>
    <p class="mt-1 text-xl font-semibold">${esc(state.prompt_question)}</p>
    <p class="mt-2 text-sm text-slate-400">Answer in the chat. Be yourself. Or don't.</p>`;
}

function stageMinigame() {
  const mine = state.my_minigame_answers;
  if (!mine) return `<p class="text-slate-400">Players are answering rapid-fire questions…</p>`;
  return `
    <p class="mb-2 text-sm text-slate-400">Quick! Answers are shown to everyone afterwards.</p>
    <div class="space-y-2">${state.minigame_questions.map((q, i) => {
      const answered = mine[i] !== null;
      const button = (value, label) => {
        const chosen = mine[i] === value;
        return `<button data-action="minigame" data-index="${i}" data-answer="${value}" ${answered ? "disabled" : ""}
          class="w-14 rounded-lg py-1.5 text-sm font-semibold ${chosen ? "bg-indigo-500" : "bg-slate-800 hover:bg-slate-700"} ${answered && !chosen ? "opacity-30" : ""}">${label}</button>`;
      };
      return `<div class="flex items-center gap-2"><p class="flex-1 text-sm">${esc(q)}</p>${button(true, "Yes")}${button(false, "No")}</div>`;
    }).join("")}</div>`;
}

function minigameTable() {
  const answers = state.minigame_reveal;
  if (!answers) return "";
  const byId = playersById();
  const ids = Object.keys(answers);
  const mark = (a) => (a === true ? "✅" : a === false ? "❌" : "·");
  return `
    <div class="overflow-x-auto"><table class="w-full text-sm">
      <thead><tr><th></th>${ids.map((id) => `<th class="px-1 text-lg" title="${esc(byId[id]?.nickname)}">${byId[id]?.avatar ?? "?"}</th>`).join("")}</tr></thead>
      <tbody>${state.minigame_questions.map((q, i) => `
        <tr class="border-t border-slate-800"><td class="py-1 pr-2 text-slate-300">${esc(q)}</td>
        ${ids.map((id) => `<td class="text-center">${mark(answers[id][i])}</td>`).join("")}</tr>`).join("")}
      </tbody></table></div>`;
}

function stageDiscussion() {
  return `<p class="mb-2 text-sm text-slate-400">Who answered like a bot? Talk it through.</p>${minigameTable()}`;
}

function stageVote() {
  const byId = playersById();
  const alive = state.players.filter((p) => p.alive);
  const progress = `<p class="mt-3 text-sm text-slate-400">${state.votes_cast} of ${alive.length} votes in. Votes are secret.</p>`;
  if (!state.you_alive) return `<p class="text-slate-300">The remaining players are voting…</p>${progress}`;
  if (state.my_vote) return `<p class="text-lg">You voted for <b>${name(byId[state.my_vote])}</b>.</p>${progress}`;
  return `
    <p class="mb-3 font-semibold">Who's the bot?</p>
    <div class="grid grid-cols-2 gap-2">${alive.filter((p) => p.id !== state.you).map((p) => `
      <button data-action="vote" data-target="${p.id}" class="rounded-xl bg-slate-800 py-3 font-medium hover:bg-rose-500/40">${name(p)}</button>`).join("")}
    </div>${progress}`;
}

function stageResult() {
  const result = state.last_result;
  const out = playersById()[result?.player_id];
  let headline;
  if (!result?.player_id) headline = "🤝 It's a tie. Nobody is eliminated.";
  else if (result.was_bot) headline = `🎉 ${name(out)} was the bot! Humans win.`;
  else headline = `${name(out)} was eliminated.<br><span class="text-slate-300">Human. The bot is still among you.</span>`;

  let footer = "";
  if (state.winner === "bot") {
    const humansLeft = state.players.filter((p) => p.alive).length - 1;
    footer = humansLeft <= 2
      ? `<p class="mt-2 font-semibold text-rose-300">🤖 Only ${humansLeft} humans left. The bot wins.</p>`
      : `<p class="mt-2 font-semibold text-rose-300">🤖 The bot survived all ${state.max_rounds} rounds. The bot wins.</p>`;
  }
  return `<p class="text-xl font-semibold leading-snug">${headline}</p>${footer}`;
}

function stageGaveAway() {
  if (state.my_gave_away_done) return `<p class="text-slate-300">Thanks! Waiting for the others…</p>`;
  const messages = state.bot_messages ?? [];
  return `
    <p class="font-semibold">Which message gave it away?</p>
    <p class="mb-3 text-sm text-slate-400">Tap the bot's message that made you suspicious.</p>
    <div class="max-h-60 space-y-2 overflow-y-auto">${messages.map((m) => `
      <button data-action="gave_away" data-message="${m.id}" class="block w-full rounded-xl bg-slate-800 px-4 py-2 text-left hover:bg-indigo-500/40">
        <span class="text-xs text-slate-400">Round ${m.round}</span><br>${esc(m.text)}</button>`).join("")}
    </div>
    <button data-action="gave_away" data-message="" class="mt-3 w-full rounded-xl border border-slate-700 py-2 text-slate-300 hover:bg-slate-800">None / just a guess</button>`;
}

function stageGameOver() {
  const bot = state.players.find((p) => p.is_bot);
  const humansWon = state.winner === "humans";
  return `
    <p class="text-2xl font-bold">${humansWon ? "🎉 Humans win!" : "🤖 The bot wins!"}</p>
    <p class="mt-1 text-slate-300">The bot was <b>${name(bot)}</b>. Its messages are marked 🤖 below.</p>
    <button data-action="leave" class="mt-4 w-full rounded-xl bg-indigo-500 py-3 font-semibold hover:bg-indigo-400">Play again</button>`;
}

function renderChat() {
  const chat = $("chat");
  const over = state.phase === "game_over";
  // Redraw only when something changed, so reading older messages isn't interrupted.
  const signature = state.messages.length + (over ? 1000000 : 0);
  if (signature === renderedMessageCount) return;
  renderedMessageCount = signature;

  const nearBottom = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 80;
  const byId = playersById();
  const botId = over ? state.players.find((p) => p.is_bot)?.id : null;
  let lastRound = null;

  chat.innerHTML = state.messages.map((m) => {
    const author = byId[m.player_id];
    const mine = m.player_id === state.you;
    const divider = m.round !== lastRound ? `<p class="py-1 text-center text-xs text-slate-500">— Round ${m.round} —</p>` : "";
    lastRound = m.round;
    return `${divider}
      <div class="flex ${mine ? "justify-end" : ""}">
        <div class="max-w-[80%] rounded-2xl px-3 py-2 ${mine ? "bg-indigo-500/80" : "bg-slate-800"} ${m.player_id === botId ? "ring-2 ring-rose-400" : ""}">
          ${mine ? "" : `<p class="text-xs text-slate-400">${name(author)}${m.player_id === botId ? " 🤖" : ""}</p>`}
          <p class="break-words">${esc(m.text)}</p>
        </div>
      </div>`;
  }).join("") || `<p class="pt-6 text-center text-sm text-slate-500">No messages yet.</p>`;

  if (nearBottom || over) chat.scrollTop = chat.scrollHeight;
}

// ------------------------------------------------------------ countdown

setInterval(() => {
  const timer = $("timer");
  if (!state?.phase_ends_at) { timer.textContent = "—"; return; }
  const nowOnServer = Date.now() + clockOffsetMs;
  const seconds = Math.max(0, Math.ceil((state.phase_ends_at * 1000 - nowOnServer) / 1000));
  timer.textContent = seconds;
  timer.classList.toggle("text-rose-400", seconds <= 5);
}, 250);

// ------------------------------------------------------------ input

let toastTimeout;
function toast(text) {
  const el = $("toast");
  el.textContent = text;
  el.classList.remove("hidden");
  clearTimeout(toastTimeout);
  toastTimeout = setTimeout(() => el.classList.add("hidden"), 2500);
}

$("create-btn").addEventListener("click", async () => {
  const response = await fetch("/api/rooms", { method: "POST" });
  if (!response.ok) return toast("Couldn't create a room.");
  connect((await response.json()).code);
});

$("join-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const code = $("join-code").value.trim();
  if (code.length === 4) connect(code);
  else toast("Room codes have 4 letters.");
});

$("start-btn").addEventListener("click", () => send({ type: "start" }));

$("copy-link").addEventListener("click", async () => {
  await navigator.clipboard.writeText(`${location.origin}/?room=${roomCode}`);
  toast("Invite link copied");
});

$("chat-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const input = $("chat-input");
  if (!input.value.trim()) return;
  send({ type: "chat", text: input.value });
  input.value = "";
});

$("stage").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  const { action } = button.dataset;
  if (action === "vote") send({ type: "vote", target: button.dataset.target });
  if (action === "minigame") send({ type: "minigame_answer", index: Number(button.dataset.index), answer: button.dataset.answer === "true" });
  if (action === "gave_away") send({ type: "gave_away", message_id: button.dataset.message || null });
  if (action === "leave") leaveRoom();
});

// Opening an invite link (/?room=ABCD) joins that room straight away.
const invited = new URLSearchParams(location.search).get("room");
if (invited) connect(invited);
else show("home");
