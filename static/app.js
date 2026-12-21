// Who's the Bot? browser client.
// The server sends this player's full view of the game after every change;
// the page just draws it. All rules and timers live on the server.

const $ = (id) => document.getElementById(id);

let ws = null;
let state = null;
let myId = null;
let roomCode = null;
let clockOffsetMs = 0; // server clock minus this browser's clock
let renderedChat = "";
let phaseKey = null; // "round:phase", to measure each phase's full length for the timer ring
let phaseTotalS = 1;

const CHAT_PHASES = new Set(["prompt", "discussion"]);

// Player text is always escaped before it goes into HTML, so a message like
// <img src=x onerror=...> shows as text instead of running in everyone's browser.
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

// ------------------------------------------------------------ icons (stroke SVG, 24x24)

const ICONS = {
  chat: '<path d="M4 5h16v11H10l-5 4v-4H4z"/>',
  bolt: '<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>',
  eye: '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
  gavel: '<path d="m14 4 6 6M11 7l6 6M12.5 5.5l-6 6M7 10l7 7M4 20l6-6M3 21h8"/>',
  search: '<circle cx="11" cy="11" r="6"/><path d="m20 20-4.5-4.5"/>',
  flag: '<path d="M5 21V4h12l-2.5 4L17 12H5"/>',
  send: '<path d="M4 12 20 4l-5 16-3-7z"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3"/>',
  chip: '<rect x="7" y="7" width="10" height="10" rx="1"/><path d="M10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4"/>',
  ghost: '<path d="M5 21V11a7 7 0 0 1 14 0v10l-2.5-2-2.5 2-2-2-2 2-2.5-2z"/><path d="M9.5 11h.01M14.5 11h.01"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
};
const icon = (name) => `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] ?? ""}</svg>`;

const PHASES = {
  prompt: ["Answer the question", "chat"],
  minigame: ["Rapid fire", "bolt"],
  discussion: ["Discuss", "eye"],
  vote: ["Vote", "target"],
  result: ["The verdict", "gavel"],
  gave_away: ["What gave it away?", "search"],
  game_over: ["Unmasked", "flag"],
};

// ------------------------------------------------------------ masks
// Every player wears an animal mask in their nickname's colour ("Blue Owl").
// A mask is a face shape with eye holes, plus the animal's own ears and features.

const INK = "#16161d";
const PAPER = "#fbfaf6";
const COLOURS = {
  Blue: "#2a4bff", Red: "#ff4b3e", Green: "#00a95c", Golden: "#ffb000",
  Silver: "#a3abb5", Purple: "#7a3cff", Orange: "#ff7a1a", Pink: "#ff3d8b",
};
const FACE = "M10 27C10 15 20 9 32 9s22 6 22 18c0 15-10 27-22 29C20 54 10 42 10 27z";

// Each animal: [drawn behind the face, drawn on top of the face]. `c` is the mask colour.
const ANIMALS = {
  Fox: (c) => [
    `<path d="M13 24 14 1l15 11zM51 24 50 1 35 12z" fill="${c}" stroke="${INK}" stroke-width="3" stroke-linejoin="round"/>`,
    `<path d="M24 41l8 11 8-11c-5 2-11 2-16 0z" fill="${PAPER}" stroke="${INK}" stroke-width="2.5" stroke-linejoin="round"/>`,
  ],
  Owl: (c) => [
    `<path d="M15 17 10 1l17 10zM49 17l5-16-17 10z" fill="${c}" stroke="${INK}" stroke-width="3" stroke-linejoin="round"/>`,
    `<circle cx="23" cy="28" r="9" fill="${PAPER}" stroke="${INK}" stroke-width="2.5"/><circle cx="41" cy="28" r="9" fill="${PAPER}" stroke="${INK}" stroke-width="2.5"/>
     <path d="M28.5 37 32 46l3.5-9z" fill="#ffc531" stroke="${INK}" stroke-width="2.5" stroke-linejoin="round"/>`,
  ],
  Tiger: (c) => [
    `<circle cx="16" cy="13" r="7" fill="${c}" stroke="${INK}" stroke-width="3"/><circle cx="48" cy="13" r="7" fill="${c}" stroke="${INK}" stroke-width="3"/>`,
    `<path d="M32 10v8M24 12l3 7M40 12l-3 7M11 30h6M11 36h5M53 30h-6M53 36h-5" stroke="${INK}" stroke-width="3" stroke-linecap="round"/>
     <path d="M28 42h8l-4 4z" fill="${INK}"/>`,
  ],
  Panda: (c) => [
    `<circle cx="15" cy="13" r="8" fill="${INK}"/><circle cx="49" cy="13" r="8" fill="${INK}"/>`,
    `<ellipse cx="22" cy="29" rx="9" ry="7" transform="rotate(-20 22 29)" fill="${INK}"/><ellipse cx="42" cy="29" rx="9" ry="7" transform="rotate(20 42 29)" fill="${INK}"/>
     <ellipse cx="32" cy="42" rx="4" ry="3" fill="${INK}"/>`,
  ],
  Frog: (c) => [
    `<circle cx="20" cy="13" r="9" fill="${c}" stroke="${INK}" stroke-width="3"/><circle cx="44" cy="13" r="9" fill="${c}" stroke="${INK}" stroke-width="3"/>
     <circle cx="20" cy="12" r="4" fill="${PAPER}"/><circle cx="44" cy="12" r="4" fill="${PAPER}"/>`,
    `<path d="M19 42q13 9 26 0" fill="none" stroke="${INK}" stroke-width="3" stroke-linecap="round"/>`,
  ],
  Elephant: (c) => [
    `<ellipse cx="9" cy="30" rx="10" ry="14" fill="${c}" stroke="${INK}" stroke-width="3"/><ellipse cx="55" cy="30" rx="10" ry="14" fill="${c}" stroke="${INK}" stroke-width="3"/>`,
    `<path d="M32 36c0 12-2 20-10 22" fill="none" stroke="${INK}" stroke-width="10" stroke-linecap="round"/>
     <path d="M32 36c0 12-2 20-10 22" fill="none" stroke="${c}" stroke-width="5" stroke-linecap="round"/>`,
  ],
  Monkey: (c) => [
    `<circle cx="9" cy="29" r="8" fill="${c}" stroke="${INK}" stroke-width="3"/><circle cx="55" cy="29" r="8" fill="${c}" stroke="${INK}" stroke-width="3"/>`,
    `<ellipse cx="32" cy="43" rx="12" ry="8" fill="${PAPER}" stroke="${INK}" stroke-width="2.5"/><path d="M28 42h.01M36 42h.01" stroke="${INK}" stroke-width="3" stroke-linecap="round"/>`,
  ],
  Peacock: (c) => [
    `<path d="M32 10 21 0M32 10V-2M32 10 43 0" stroke="${INK}" stroke-width="2.5"/>
     <circle cx="21" cy="0" r="4" fill="#00a95c" stroke="${INK}" stroke-width="2"/><circle cx="32" cy="-3" r="4" fill="#2a4bff" stroke="${INK}" stroke-width="2"/><circle cx="43" cy="0" r="4" fill="#00a95c" stroke="${INK}" stroke-width="2"/>`,
    `<path d="M28.5 37 32 45l3.5-8z" fill="#ffc531" stroke="${INK}" stroke-width="2.5" stroke-linejoin="round"/>`,
  ],
  Turtle: (c) => [
    "",
    `<path d="M21 15l11-5 11 5v5l-11 4-11-4z" fill="none" stroke="${INK}" stroke-width="2.5" stroke-linejoin="round"/>
     <path d="M24 43q8 5 16 0" fill="none" stroke="${INK}" stroke-width="3" stroke-linecap="round"/>`,
  ],
  Koala: (c) => [
    `<circle cx="11" cy="17" r="11" fill="${c}" stroke="${INK}" stroke-width="3"/><circle cx="53" cy="17" r="11" fill="${c}" stroke="${INK}" stroke-width="3"/>
     <circle cx="11" cy="17" r="5" fill="${PAPER}"/><circle cx="53" cy="17" r="5" fill="${PAPER}"/>`,
    `<ellipse cx="32" cy="40" rx="6" ry="8" fill="${INK}"/>`,
  ],
};

// `machine`: the bot's mask once it's caught: cracked, with glowing eyes and a circuit trace.
function mask(nickname, { machine = false, blank = false } = {}) {
  const [colourName, animal] = String(nickname ?? "").split(" ");
  const c = blank ? "#d5d4ce" : COLOURS[colourName] ?? "#a3abb5";
  const [behind, front] = blank ? ["", ""] : (ANIMALS[animal] ?? ANIMALS.Turtle)(c);
  const crack = machine
    ? `<path d="M33 9 29 20l6 5-5 9 4 8-3 12" fill="none" stroke="${INK}" stroke-width="2.5" stroke-linejoin="round"/>
       <path d="M44 38h4v6h3M20 38h-4v6h-3" fill="none" stroke="#ffc531" stroke-width="2"/>`
    : "";
  return `<svg class="mask${machine ? " machine" : ""}" viewBox="-2 -8 68 70" aria-hidden="true">
    <path d="${FACE}" fill="${INK}" transform="translate(3 3)"/>
    ${behind}
    <path d="${FACE}" fill="${c}" stroke="${INK}" stroke-width="3"/>
    <path d="${FACE}" fill="none" stroke="#2a4bff" stroke-width="1.5" opacity=".45" transform="translate(-2 1)"/>
    ${front}
    <ellipse class="eye" cx="23" cy="28" rx="5.5" ry="4"/><ellipse class="eye" cx="41" cy="28" rx="5.5" ry="4"/>
    ${crack}
  </svg>`;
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
  renderedChat = "";
  ws?.close();
  history.replaceState(null, "", "/");
  show("home");
}

// ------------------------------------------------------------ rendering

function show(screen) {
  for (const id of ["home", "lobby", "game"]) $(id).classList.toggle("on", id === screen);
}

function playersById() {
  return Object.fromEntries(state.players.map((p) => [p.id, p]));
}

const botRevealed = (p) => state.phase === "game_over" && p?.is_bot;

function render() {
  if (state.phase === "lobby") return renderLobby();
  show("game");
  renderHeader();
  renderPlayers();
  renderStage();
  renderChat();
}

function renderLobby() {
  show("lobby");
  $("lobby-code").textContent = state.code;
  $("lobby-count").textContent = `${state.humans_joined} of ${state.min_humans} players here`;
  $("start-btn").disabled = state.humans_joined < state.min_humans;
  // Six seats: humans fill in as they join; the last one is the bot's, always locked.
  $("seats").innerHTML = Array.from({ length: 6 }, (_, i) => {
    if (i === 5) return `<div class="seat-slot" title="Someone is already here">${icon("lock")}</div>`;
    return i < state.humans_joined
      ? `<div class="seat-slot filled">${mask("", { blank: true })}</div>`
      : `<div class="seat-slot">${icon("plus")}</div>`;
  }).join("");
}

function renderHeader() {
  const [label, iconName] = PHASES[state.phase] ?? [state.phase, "chat"];
  const me = playersById()[state.you];
  $("phase-icon").innerHTML = icon(iconName);
  $("phase-label").textContent = label;
  $("round-label").textContent = `Round ${state.round} of ${state.max_rounds} · Room ${state.code}`;
  $("me").innerHTML = state.you_alive
    ? `<div>You are<b>${esc(me?.nickname)}</b></div>${mask(me?.nickname)}`
    : `<div>Eliminated<b>spectating</b></div><span class="phase-icon" style="background:#fff;color:#16161d">${icon("ghost")}</span>`;

  const key = `${state.round}:${state.phase}`;
  if (key !== phaseKey && state.phase_ends_at) {
    phaseKey = key;
    phaseTotalS = Math.max(1, state.phase_ends_at - (Date.now() + clockOffsetMs) / 1000);
  }

  const canChat = state.you_alive && CHAT_PHASES.has(state.phase);
  $("chat-input").disabled = !canChat;
  $("chat-send").disabled = !canChat;
  $("chat-input").placeholder = canChat
    ? "Type like a human…"
    : state.you_alive ? "Chat opens when you answer or discuss" : "Spectators can't chat";
}

function renderPlayers() {
  $("players").innerHTML = state.players.map((p) => {
    const bot = botRevealed(p);
    const classes = ["seat", p.id === state.you ? "you" : "", p.alive ? "" : "out", bot ? "bot" : ""].join(" ");
    const tag = bot ? `<span class="tag bot">BOT</span>` : p.alive ? "" : `<span class="tag out">OUT</span>`;
    return `<div class="${classes}">${mask(p.nickname, { machine: bot })}${tag}<span>${esc(p.nickname)}</span></div>`;
  }).join("");
}

function renderStage() {
  const html = {
    prompt: stagePrompt,
    minigame: stageMinigame,
    discussion: stageDiscussion,
    vote: stageVote,
    result: stageResult,
    gave_away: stageGaveAway,
    game_over: stageGameOver,
  }[state.phase]?.() ?? "";
  // Keep the stage as it is if nothing changed, so buttons don't flicker under the finger.
  if ($("stage").dataset.html !== html) {
    $("stage").dataset.html = html;
    $("stage").innerHTML = html;
  }
}

function stagePrompt() {
  return `
    <p class="kicker">${icon("chat")}Everyone answers</p>
    <p class="question">${esc(state.prompt_question)}</p>
    <p class="hint">Answer in the chat. Be yourself. Or don't.</p>`;
}

function stageMinigame() {
  const mine = state.my_minigame_answers;
  if (!mine) return `<p class="kicker">${icon("bolt")}Rapid fire</p><p class="hint">Players are answering quick questions…</p>`;
  return `
    <p class="kicker">${icon("bolt")}Quick, before time runs out</p>
    <p class="hint" style="margin-bottom:12px">Everyone sees the answers afterwards.</p>
    <div class="rows">${state.minigame_questions.map((q, i) => {
      const answered = mine[i] !== null;
      const button = (value, label) => {
        const chosen = mine[i] === value;
        return `<button data-action="minigame" data-index="${i}" data-answer="${value}" ${answered ? "disabled" : ""}
          class="btn ${chosen ? "chosen" : ""} ${answered && !chosen ? "faded" : ""}">${label}</button>`;
      };
      return `<div class="row"><p>${esc(q)}</p><div class="yn">${button(true, "Yes")}${button(false, "No")}</div></div>`;
    }).join("")}</div>`;
}

function minigameTable() {
  const answers = state.minigame_reveal;
  if (!answers) return "";
  const byId = playersById();
  const ids = Object.keys(answers);
  const dot = (a) => `<span class="dot ${a === true ? "y" : a === false ? "n" : "none"}" title="${a === true ? "Yes" : a === false ? "No" : "No answer"}"></span>`;
  return `
    <p class="hint" style="margin:12px 0 6px">Rapid fire answers: filled = yes, empty = no.</p>
    <div class="scroll"><table class="reveal">
      <thead><tr><th></th>${ids.map((id) => `<th title="${esc(byId[id]?.nickname)}">${mask(byId[id]?.nickname)}</th>`).join("")}</tr></thead>
      <tbody>${state.minigame_questions.map((q, i) => `
        <tr><td>${esc(q)}</td>${ids.map((id) => `<td>${dot(answers[id][i])}</td>`).join("")}</tr>`).join("")}
      </tbody></table></div>`;
}

function stageDiscussion() {
  return `<p class="kicker">${icon("eye")}Discuss</p><p class="question">Who answered like a machine?</p>${minigameTable()}`;
}

function stageVote() {
  const byId = playersById();
  const alive = state.players.filter((p) => p.alive);
  const progress = `<p class="hint" style="margin-top:12px">${state.votes_cast} of ${alive.length} votes in. Votes are secret.</p>`;
  if (!state.you_alive) return `<p class="kicker">${icon("target")}Vote</p><p class="question">The others are voting…</p>${progress}`;
  if (state.my_vote) {
    const target = byId[state.my_vote];
    return `<div class="verdict">${mask(target?.nickname)}<div><p class="kicker">${icon("target")}Vote cast</p>
      <p class="question">You voted for ${esc(target?.nickname)}.</p></div></div>${progress}`;
  }
  return `
    <p class="kicker">${icon("target")}Vote</p>
    <p class="question">Who's behind the machine mask?</p>
    <div class="suspects">${alive.filter((p) => p.id !== state.you).map((p) => `
      <button data-action="vote" data-target="${p.id}" class="suspect">${mask(p.nickname)}${esc(p.nickname)}</button>`).join("")}
    </div>${progress}`;
}

function stageResult() {
  const result = state.last_result;
  const out = playersById()[result?.player_id];
  let body;
  if (!result?.player_id) {
    body = `<div><span class="stamp tie">TIE</span><p class="question">Nobody is out this round.</p></div>`;
  } else if (result.was_bot) {
    body = `${mask(out?.nickname, { machine: true })}<div><span class="stamp bot">MACHINE</span>
      <p class="question">${esc(out?.nickname)} was the bot. Humans win.</p></div>`;
  } else {
    body = `${mask(out?.nickname)}<div><span class="stamp human">HUMAN</span>
      <p class="question">${esc(out?.nickname)} was human. The bot is still among you.</p></div>`;
  }
  let footer = "";
  if (state.winner === "bot") {
    const humansLeft = state.players.filter((p) => p.alive).length - 1;
    footer = humansLeft <= 2
      ? `<p class="hint" style="margin-top:12px;color:#e0261b;font-weight:800">Only ${humansLeft} humans left. The bot wins.</p>`
      : `<p class="hint" style="margin-top:12px;color:#e0261b;font-weight:800">The bot survived all ${state.max_rounds} rounds. The bot wins.</p>`;
  }
  return `<div class="verdict">${body}</div>${footer}`;
}

function stageGaveAway() {
  if (state.my_gave_away_done) return `<p class="kicker">${icon("search")}Thanks</p><p class="question">Waiting for the others…</p>`;
  const messages = state.bot_messages ?? [];
  return `
    <p class="kicker">${icon("search")}One last question</p>
    <p class="question">Which message gave it away?</p>
    <p class="hint" style="margin-bottom:12px">Pick the bot's message that made you suspicious.</p>
    <div class="picks">${messages.map((m) => `
      <button data-action="gave_away" data-message="${esc(m.id)}" class="pick"><small>Round ${esc(m.round)}</small>${esc(m.text)}</button>`).join("")}
      <button data-action="gave_away" data-message="" class="pick none">Nothing. It was a guess.</button>
    </div>`;
}

function stageGameOver() {
  const bot = state.players.find((p) => p.is_bot);
  const humansWon = state.winner === "humans";
  return `
    <div class="over ${humansWon ? "humans" : "bot"}">
      ${mask(bot?.nickname, { machine: true })}
      <p class="big">${humansWon ? "Humans win" : "The bot wins"}</p>
      <p class="hint">The machine was <b>${esc(bot?.nickname)}</b>. Its messages are marked in the chat.</p>
      <button data-action="leave" class="btn primary">Play again</button>
    </div>`;
}

function renderChat() {
  const chat = $("chat");
  const over = state.phase === "game_over";
  // Redraw only when something changed, so reading older messages isn't interrupted.
  const signature = `${state.messages.length}:${over}`;
  if (signature === renderedChat) return;
  renderedChat = signature;

  const nearBottom = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 80;
  const byId = playersById();
  const botId = over ? state.players.find((p) => p.is_bot)?.id : null;
  let lastRound = null;

  chat.innerHTML = state.messages.map((m) => {
    const author = byId[m.player_id];
    const mine = m.player_id === state.you;
    const isBot = m.player_id === botId;
    const divider = m.round !== lastRound ? `<p class="divider">Round ${esc(m.round)}</p>` : "";
    lastRound = m.round;
    return `${divider}
      <div class="msg ${mine ? "mine" : ""} ${isBot ? "botmsg" : ""}">
        ${mask(author?.nickname, { machine: isBot })}
        <div class="bubble">${mine ? "" : `<span class="who">${esc(author?.nickname ?? "Someone")}${isBot ? " · bot" : ""}</span>`}${esc(m.text)}</div>
      </div>`;
  }).join("") || `<p class="empty">No messages yet.</p>`;

  if (nearBottom || over) chat.scrollTop = chat.scrollHeight;
}

// ------------------------------------------------------------ countdown

setInterval(() => {
  const timer = $("timer");
  const ring = $("timer-ring");
  if (!state?.phase_ends_at) {
    timer.textContent = "";
    ring.style.strokeDashoffset = 0;
    timer.parentElement.classList.remove("low");
    return;
  }
  const nowOnServer = Date.now() + clockOffsetMs;
  const left = Math.max(0, state.phase_ends_at - nowOnServer / 1000);
  const seconds = Math.ceil(left);
  timer.textContent = seconds;
  ring.style.strokeDashoffset = 119.4 * (1 - Math.min(1, left / phaseTotalS));
  timer.parentElement.classList.toggle("low", seconds <= 5);
}, 250);

// ------------------------------------------------------------ input

let toastTimeout;
function toast(text) {
  const el = $("toast");
  el.textContent = text;
  el.classList.add("on");
  clearTimeout(toastTimeout);
  toastTimeout = setTimeout(() => el.classList.remove("on"), 2500);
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

// Static icons in the HTML, and the masked crowd on the home screen (one of them twitches).
for (const el of document.querySelectorAll("[data-icon]")) el.innerHTML = icon(el.dataset.icon);
$("crowd").innerHTML = ["Blue Fox", "Golden Owl", "Pink Panda", "Green Frog", "Purple Koala", "Orange Tiger"]
  .map((name, i) => mask(name).replace('class="mask', `class="mask${i === 3 ? " odd" : ""}`)).join("");

// Opening an invite link (/?room=ABCD) joins that room straight away.
const invited = new URLSearchParams(location.search).get("room");
if (invited) connect(invited);
else show("home");
