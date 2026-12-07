"use strict";
// Big Money — клієнт. Сервер присилає повний стан гри, клієнт лише малює його і надсилає дії.

const app = document.getElementById("app");
const SESSION_KEY = "bm_session";
const DICE = ["⚀", "⚁", "⚂", "⚃", "⚄", "⚅"];

let session = JSON.parse(localStorage.getItem(SESSION_KEY) || "null");
let ws = null;
let state = null;
let me = null;
let reconnectDelay = 500;
let lastSeq = null;          // останній показаний кидок
let anim = null;             // {pid, track, pos, rolling}
const keys = {};             // щоб не перемальовувати панелі без потреби (зберігає фокус у полях)

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (n) => Number(n).toLocaleString("uk-UA");
const signed = (n) => (n >= 0 ? "+" : "−") + money(Math.abs(n));

function toast(msg, kind = false) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.className = "show" + (kind === "info" ? " info" : kind ? " ok" : "");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.className = ""), 3200);
}

function send(action, params = {}) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ action, params }));
  else toast("Немає з'єднання з сервером");
}

// ---------- мобільний режим ----------
// На вузьких екранах картка події переїжджає з центру дошки під дошку.
const phoneMQ = matchMedia("(max-width: 600px), (max-height: 500px)");
const isPhone = () => phoneMQ.matches;
phoneMQ.addEventListener("change", () => {
  if (state && state.status !== "lobby" && document.getElementById("board")) { app.innerHTML = ""; renderGame(); }
});

// ---------- налаштування ----------
const SETTINGS_KEY = "bm_settings";
const SPEEDS = {
  normal: { label: "Звичайна", spin: 700, step: 220 },
  fast: { label: "Швидка", spin: 350, step: 110 },
  off: { label: "Без анімації", spin: 0, step: 0 },
};
const settings = Object.assign({ name: localStorage.getItem("bm_name") || "", speed: "normal" },
  JSON.parse(localStorage.getItem(SETTINGS_KEY) || "{}"));
const saveSettings = () => localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
const speed = () => SPEEDS[settings.speed] || SPEEDS.normal;

// ---------- головний екран ----------
function homeShell(inner, back = true) {
  app.innerHTML = `
  <div class="center-screen">
    <div class="home-layout">
      <div class="card home">
        <h1 class="logo">BIG MONEY</h1>
        <p class="tagline">Збудуй пасивний дохід і здійсни свою мрію</p>
        ${inner}
        ${back ? `<button class="link-btn" id="back">← Головне меню</button>` : ""}
      </div>
      <div class="mascot"><img src="/static/mascot.svg" alt="Морська свинка — символ Big Money"></div>
    </div>
  </div>`;
  const b = document.getElementById("back");
  if (b) b.onclick = () => { history.replaceState(null, "", "/"); renderHome(); };
}

function renderHome(view) {
  const room = new URLSearchParams(location.search).get("room");
  view = view || (room ? "join" : "menu");
  ({ menu: homeMenu, create: homeCreate, join: homeJoin, settings: homeSettings, about: homeAbout })[view]();
}

function homeMenu() {
  homeShell(`
    <nav class="menu">
      <button class="menu-item primary" data-view="create"><span>🏠</span>Створити кімнату</button>
      <button class="menu-item" data-view="join"><span>🚪</span>Долучитися до кімнати</button>
      <button class="menu-item" data-view="settings"><span>⚙️</span>Налаштування</button>
      <button class="menu-item" data-view="about"><span>📖</span>Про проєкт</button>
    </nav>`, false);
  app.querySelectorAll("[data-view]").forEach((b) => (b.onclick = () => renderHome(b.dataset.view)));
}

const nameField = () => `<label class="field"><span>Ваше ім'я</span>
  <input id="name" placeholder="Як вас бачитимуть інші гравці" maxlength="20" value="${esc(settings.name)}"></label>`;

function readName() {
  const n = document.getElementById("name").value.trim();
  if (!n) { toast("Введіть ім'я"); return null; }
  settings.name = n; saveSettings();
  return n;
}

function homeCreate() {
  homeShell(`<h2 class="sub">Створити кімнату</h2>${nameField()}
    <p class="muted hint">Після створення ви отримаєте код кімнати, яким можна поділитися з друзями.</p>
    <button class="primary" id="go">Створити</button>`);
  const go = () => { const n = readName(); if (n) enter("/api/rooms", n); };
  document.getElementById("go").onclick = go;
  document.getElementById("name").onkeydown = (e) => e.key === "Enter" && go();
  document.getElementById("name").focus();
}

function homeJoin() {
  const room = new URLSearchParams(location.search).get("room") || "";
  homeShell(`<h2 class="sub">Долучитися до кімнати</h2>${nameField()}
    <label class="field"><span>Код кімнати</span>
      <input id="code" placeholder="Наприклад, QKN56" maxlength="5" value="${esc(room)}" class="code-input"></label>
    <button class="green" id="go">Увійти</button>`);
  const go = () => {
    const c = document.getElementById("code").value.trim().toUpperCase();
    if (!c) return toast("Введіть код кімнати");
    const n = readName(); if (n) enter(`/api/rooms/${c}/join`, n);
  };
  document.getElementById("go").onclick = go;
  app.querySelectorAll("input").forEach((i) => (i.onkeydown = (e) => e.key === "Enter" && go()));
  document.getElementById(settings.name ? "code" : "name").focus();
}

function homeSettings() {
  homeShell(`<h2 class="sub">Налаштування</h2>${nameField()}
    <div class="field"><span>Швидкість анімації</span>
      <div class="seg">${Object.entries(SPEEDS).map(([k, v]) =>
        `<button class="${settings.speed === k ? "sel" : ""}" data-speed="${k}">${v.label}</button>`).join("")}</div></div>
    <button class="primary" id="save">Зберегти</button>`);
  let chosen = settings.speed;
  app.querySelectorAll("[data-speed]").forEach((b) => (b.onclick = () => {
    chosen = b.dataset.speed;
    app.querySelectorAll("[data-speed]").forEach((x) => x.classList.toggle("sel", x === b));
  }));
  document.getElementById("save").onclick = () => {
    settings.name = document.getElementById("name").value.trim();
    settings.speed = chosen;
    saveSettings();
    toast("Налаштування збережено", true);
    renderHome("menu");
  };
}

async function homeAbout() {
  homeShell(`<h2 class="sub">Про проєкт</h2><div class="about" id="about"><p class="muted">Завантаження…</p></div>`);
  app.querySelector(".home").classList.add("wide");
  let info = null;
  try { info = await (await fetch("/api/info")).json(); } catch { /* сервер недоступний — покажемо без чисел */ }
  const el = document.getElementById("about");
  if (!el) return;
  const pct = (x) => Math.round(x * 100) + "%";
  el.innerHTML = `
    <p><b>Big Money</b> — онлайн економічна настільна гра для 1–${info ? info.max_players : 6} гравців.
    Кожен отримує випадкову професію з зарплатою та витратами і вирішує, як розпорядитися грошима.</p>
    <h3>Мета</h3>
    <p>Наростити пасивний дохід${info ? ` до ${money(info.exit_passive)}` : ""}, вирватися на друге коло й першим здійснити свою мрію.</p>
    <h3>Як грати</h3>
    <ul>
      <li>🎲 Кидайте кубик і рухайтеся колом. За кожне проходження старту — зарплата й пасивний дохід мінус витрати.</li>
      <li>📈 <b>Інвестиції</b> — оберіть одну з двох угод: бізнес, нерухомість, авто, акції або випадковий заробіток.</li>
      <li>📰 <b>Ринок</b> — змінює ціни акцій і приводить покупців на ваші активи.</li>
      <li>🏛️ <b>Податкова</b>${info ? ` — ${pct(info.tax_rate)} доходу за коло` : ""}. 💸 <b>Витрати</b> — несподівані покупки.</li>
      <li>🚔 <b>Тюрма</b> — пропуск ${info ? info.jail_turns : 2} ходів або застава.
        🏦 <b>Кредит</b> — позика${info ? `, щоколу списується ${pct(info.loan_rate)} суми` : ""}.</li>
      <li>⭐ На другому колі великі угоди та клітинки мрій. Станьте на свою мрію з достатньою сумою — і ви перемогли!</li>
    </ul>
    <p class="muted">Версія ${info ? esc(info.version) : "—"} · автор Mozok_e ·
      <a href="https://github.com/Mozok-E/Big_money" target="_blank" rel="noopener">GitHub</a></p>`;
}

async function enter(url, name) {
  try {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
    const data = await r.json();
    if (!r.ok) return toast(data.detail || "Помилка");
    session = { code: data.code, token: data.token };
    localStorage.setItem(SESSION_KEY, JSON.stringify(session));
    history.replaceState(null, "", `/?room=${data.code}`);
    connect();
  } catch { toast("Сервер недоступний"); }
}

function leave() {
  send("leave");
  localStorage.removeItem(SESSION_KEY);
  session = null; state = null;
  if (ws) { ws.onclose = null; ws.close(); }
  history.replaceState(null, "", "/");
  renderHome();
}

// ---------- з'єднання ----------
function connect() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws/${session.code}`);
  ws.onopen = () => { reconnectDelay = 500; ws.send(JSON.stringify({ token: session.token })); };
  ws.onmessage = (e) => {
    const msg = JSON.parse(e.data);
    if (msg.type === "state") { me = msg.you; onState(msg.state); }
    else if (msg.type === "error") toast(msg.message);
    else if (msg.type === "gone") { localStorage.removeItem(SESSION_KEY); session = null; ws.onclose = null; toast(msg.message); renderHome(); }
  };
  ws.onclose = () => {
    if (!session) return;
    setTimeout(connect, reconnectDelay);
    reconnectDelay = Math.min(reconnectDelay * 2, 8000);
  };
}

function onState(s) {
  const prev = state;
  state = s;
  if (s.status === "lobby") { Object.keys(keys).forEach((k) => delete keys[k]); return renderLobby(); }
  const roll = s.last_roll;
  if (roll && prev && prev.status !== "lobby" && lastSeq !== null && roll.seq !== lastSeq) {
    lastSeq = roll.seq;
    return animateRoll(roll);
  }
  if (roll) lastSeq = roll.seq; else lastSeq = 0;
  renderGame();
}

// ---------- лобі ----------
function renderLobby() {
  const s = state;
  const my = s.players.find((p) => p.id === me);
  const isHost = s.host_id === me;
  const link = `${location.origin}/?room=${s.code}`;
  const ready = s.players.every((p) => p.dream_id);
  const dreamOf = (id) => s.dreams.find((d) => d.id === id);
  app.innerHTML = `
  <div class="center-screen">
    <div class="card lobby">
      <div class="row" style="justify-content:space-between;flex-wrap:wrap">
        <div><h2>Кімната очікування</h2><span class="muted">Надішліть друзям код або посилання</span></div>
        <div class="row">
          <div class="code-box">Код: <b>${esc(s.code)}</b></div>
          <button id="copy">Копіювати посилання</button>
        </div>
      </div>
      <div class="lobby-grid">
        <div>
          <h3>Гравці (${s.players.length})</h3>
          <div class="plist">${s.players.map((p) => `
            <div class="pitem ${p.connected ? "" : "offline"}">
              <span class="dot" style="background:${p.color}"></span>
              <div style="flex:1"><b>${esc(p.name)}</b>${p.id === s.host_id ? " 👑" : ""}${p.id === me ? " <span class='muted'>(ви)</span>" : ""}<br>
              <small class="muted">${p.dream_id ? dreamOf(p.dream_id).icon + " " + esc(dreamOf(p.dream_id).title) : "обирає мрію…"}</small></div>
            </div>`).join("")}
          </div>
          <div style="margin-top:16px;display:flex;flex-direction:column;gap:8px">
            ${isHost ? `<button class="primary big-btn" id="start" ${ready ? "" : "disabled"}>Почати гру</button>
              ${ready ? "" : "<small class='muted'>Усі гравці мають обрати мрію</small>"}`
              : "<span class='muted'>Очікуємо, поки власник кімнати почне гру…</span>"}
            <button class="small" id="leave">Вийти з кімнати</button>
          </div>
        </div>
        <div>
          <h3>Оберіть свою мрію</h3>
          <p class="muted" style="margin-top:-6px">Здійсніть її на другому колі, щоб перемогти. Вийти на друге коло можна з пасивним доходом від ${money(s.rules.exit_passive)}.</p>
          <div class="dreams">${s.dreams.map((d) => `
            <button class="dream ${my && my.dream_id === d.id ? "sel" : ""}" data-dream="${d.id}">
              <span class="ic">${d.icon}</span><b>${esc(d.title)}</b><small>${esc(d.description)}</small><span class="pr">${money(d.price)}</span>
            </button>`).join("")}
          </div>
        </div>
      </div>
    </div>
  </div>`;
  document.getElementById("copy").onclick = () => navigator.clipboard.writeText(link).then(() => toast("Посилання скопійовано", true), () => toast(link, true));
  document.getElementById("leave").onclick = leave;
  const st = document.getElementById("start");
  if (st) st.onclick = () => send("start");
  app.querySelectorAll("[data-dream]").forEach((b) => (b.onclick = () => send("choose_dream", { dream_id: b.dataset.dream })));
}

// ---------- дошка ----------
// Координати клітинок по периметру квадрата: старт у правому нижньому куті, рух проти годинникової стрілки.
function perimeter(size, offset) {
  const out = [];
  const lo = 1 + offset, hi = offset + size;
  for (let c = hi; c >= lo; c--) out.push([hi, c]);
  for (let r = hi - 1; r >= lo; r--) out.push([r, lo]);
  for (let c = lo + 1; c <= hi; c++) out.push([lo, c]);
  for (let r = lo + 1; r <= hi - 1; r++) out.push([r, hi]);
  return out;
}
const OUTER_XY = perimeter(9, 0);
const INNER_XY = perimeter(7, 1);

function displayPos(p) {
  if (anim && anim.pid === p.id) return { track: anim.track, pos: anim.pos };
  return { track: p.track, pos: p.pos };
}

function boardHTML() {
  const s = state;
  const my = s.players.find((p) => p.id === me);
  const cur = s.players.find((p) => p.id === s.turn_player);
  const tokensAt = (track, i) => s.players.filter((p) => !p.bankrupt).filter((p) => { const d = displayPos(p); return d.track === track && d.pos === i; })
    .map((p) => `<div class="token ${p.id === me ? "me" : ""}" style="background:${p.color}" title="${esc(p.name)}">${esc(p.name[0] || "?").toUpperCase()}</div>`).join("");
  const cell = (track, c, i, [r, col]) => {
    const curPos = cur && displayPos(cur);
    const active = curPos && curPos.track === track && curPos.pos === i;
    const mine = c.dream_id && my && c.dream_id === my.dream_id;
    return `<div class="cell ${track} t-${c.type} ${mine ? "mydream" : ""} ${active ? "active" : ""}" style="grid-row:${r};grid-column:${col}" title="${esc(c.label)}">
      <span class="ic">${c.icon}</span><span class="lb">${esc(c.label)}</span><div class="tokens">${tokensAt(track, i)}</div></div>`;
  };
  return s.board.outer.map((c, i) => cell("outer", c, i, OUTER_XY[i])).join("") +
         s.board.inner.map((c, i) => cell("inner", c, i, INNER_XY[i])).join("") +
         `<div class="center" id="center"></div>`;
}

// ---------- центр: подія і дії ----------
function optionHTML(o, i, my, canAct, pend) {
  const isStock = o.category === "stock";
  const isLucky = o.category === "lucky";
  const enough = isLucky || my.cash >= o.price;
  const chosen = pend.chosen === i;
  let body = "";
  if (isLucky) body = `<div class="kv"><span>Заробіток</span><b class="pos">${signed(o.amount)}</b></div>`;
  else if (isStock) body = `<div class="kv"><span>Ціна акції</span><b>${money(o.price)}</b></div>
      <div class="kv"><span>Можна купити</span><b>${money(Math.floor(my.cash / o.price))} шт.</b></div>`;
  else body = `<div class="kv"><span>Ціна</span><b>${money(o.price)}</b></div>
      <div class="kv"><span>Дохід за коло</span><b class="pos">${signed(o.income)}</b></div>
      ${o.expense ? `<div class="kv"><span>Витрати за коло</span><b class="neg">−${money(o.expense)}</b></div>` : ""}`;
  let btn = "";
  if (canAct) {
    if (isStock) btn = `<div class="row"><input type="number" min="1" max="${Math.floor(my.cash / o.price)}" value="${Math.max(1, Math.floor(my.cash / o.price / 2))}" id="qty${i}"><button class="green small" data-choose="${i}" ${enough ? "" : "disabled"}>Купити</button></div>`;
    else btn = `<button class="${isLucky ? "green" : "primary"}" data-choose="${i}" ${enough ? "" : "disabled"}>${isLucky ? "Отримати" : "Купити"}</button>`;
    if (!enough) btn += `<small class="neg">Не вистачає ${money(o.price - my.cash)}</small>`;
  }
  return `<div class="opt ${chosen ? "chosen" : ""}"><span class="badge">${esc(o.category_name)}</span><h4>${esc(o.title)}</h4>
    <div class="desc">${esc(o.description || "")}</div>${body}${btn}</div>`;
}

function centerHTML() {
  const s = state;
  const my = s.players.find((p) => p.id === me);
  const cur = s.players.find((p) => p.id === s.turn_player);
  const myTurn = cur && cur.id === me && s.status === "playing";
  const pend = s.pending;
  const face = anim && anim.rolling ? DICE[Math.floor(Math.random() * 6)] : s.last_roll ? DICE[s.last_roll.value - 1] : "🎲";

  if (s.status === "finished") {
    const w = s.players.find((p) => p.id === s.winner);
    return {
      head: `<div class="winner">🏆 ${w ? esc(w.name) + " перемагає!" : "Гру завершено"}</div>`,
      action: `${w ? `<p style="text-align:center" class="muted">${esc(w.profession)} · готівка ${money(w.cash)} · пасивний дохід ${money(w.passive)}</p>` : ""}
      <div class="actions"><button class="primary" id="newgame">Нова гра</button></div>`,
    };
  }

  let head = `<div class="turn-head">
    <div><span class="dot" style="display:inline-block;background:${cur.color}"></span> <b>${myTurn ? "Ваш хід" : "Хід: " + esc(cur.name)}</b>
    <div class="muted sub-line">${esc(cur.profession)} · ${cur.track === "inner" ? "перше коло" : "друге коло"}</div></div>
    <div class="dice ${anim && anim.rolling ? "rolling" : ""}">${face}</div></div>`;

  if (anim) return { head, action: `<div class="muted moving">${esc(cur.name)} рухається…</div>` };

  let body = "";
  const canAct = myTurn && s.phase === "decide";
  if (s.phase === "roll") {
    body = myTurn ? `<div class="actions" style="flex:1;align-items:center"><button class="primary big-btn" id="roll">🎲 Кинути кубик</button></div>`
      : `<p class="muted" style="text-align:center">Очікуємо кидок кубика…</p>`;
  } else if (s.phase === "jail") {
    body = `<div class="event bad"><h3>🚔 Тюрма</h3><p>Залишилось пропустити ходів: ${pend.turns}. Застава: ${money(pend.bail)}.</p>
      ${myTurn ? `<div class="actions"><button class="primary" id="jail-pay" ${my.cash >= pend.bail ? "" : "disabled"}>Внести заставу</button><button id="jail-wait">Пропустити хід</button></div>` : ""}</div>`;
  } else if (pend) {
    if (pend.type === "invest") {
      body = `<div class="event"><h3>📈 ${pend.options.length > 1 ? "Інвестиції: оберіть одну угоду" : "Велика угода"}</h3>
        <div class="options">${pend.options.map((o, i) => optionHTML(o, i, cur, canAct, pend)).join("")}</div>
        ${pend.skipped ? "<p class='muted'>Угоду пропущено</p>" : ""}</div>`;
    } else if (pend.type === "credit") {
      body = `<div class="event"><h3>🏦 Банк</h3>
        <p>${pend.text ? esc(pend.text) : `Можна взяти кредит. Щоразу при проходженні старту списується ${Math.round(pend.rate * 100)}% від суми.`}</p>
        ${pend.taken ? `<p class="pos">Взято кредит ${money(pend.taken)}</p>` : ""}
        ${canAct ? `<div class="actions">${pend.options.map((a) => `<button class="green" data-loan="${a}">${money(a)} <small>(−${money(Math.round(a * pend.rate))}/коло)</small></button>`).join("")}</div>` : ""}</div>`;
    } else if (pend.type === "market") {
      body = `<div class="event"><h3>📰 ${esc(pend.title)}</h3><p>${esc(pend.text)}</p>
        ${pend.buyer && myTurn ? `<p class="gold">Продайте активи в панелі «Мої активи» за підвищеною ціною.</p>` : ""}</div>`;
    } else if (pend.type === "dream") {
      const d = pend.dream;
      body = `<div class="event"><h3>${d.icon} ${esc(d.title)}</h3><p>${esc(d.description)}</p><div class="kv"><span>Ціна</span><b class="gold">${money(d.price)}</b></div>
        ${pend.own ? (canAct ? `<div class="actions" style="margin-top:8px"><button class="primary big-btn" id="buy-dream" ${my.cash >= d.price ? "" : "disabled"}>Здійснити мрію!</button></div>
          ${my.cash >= d.price ? "" : `<p class="neg">Не вистачає ${money(d.price - my.cash)}</p>`}` : "") : "<p class='muted'>Це не ваша мрія.</p>"}</div>`;
    } else {
      body = `<div class="event ${pend.bad ? "bad" : ""}"><h3>${esc(pend.title)}</h3><p>${esc(pend.text)}</p></div>`;
    }
  }

  let foot = "";
  if (myTurn && s.phase === "decide") foot = `<div class="actions"><button id="skip">Пропустити</button></div>`;
  if (myTurn && s.phase === "end") {
    foot = my.cash < 0
      ? `<div class="event bad"><b>Готівка в мінусі (${money(my.cash)}).</b> Продайте активи чи акції в панелі «Мої активи»${s.emergency_loan ? " або візьміть екстрений кредит" : ""}.
          <div class="actions" style="margin-top:8px">
          ${s.emergency_loan ? `<button class="green" id="emergency">Екстрений кредит ${money(s.emergency_loan)} (−${money(Math.round(s.emergency_loan * s.rules.loan_rate))}/коло)</button>` : ""}
          <button class="red" id="bankrupt">Оголосити банкрутство</button></div></div>`
      : `<div class="actions"><button class="primary" id="end">Завершити хід ➜</button></div>`;
    if (my.track === "inner" && my.passive >= s.rules.exit_passive && my.cash >= 0)
      foot = `<p class="gold" style="text-align:center">🚀 Пасивний дохід достатній — після цього ходу ви виходите на друге коло!</p>` + foot;
  }
  return { head, action: body + foot };
}

function bindCenter() {
  const on = (id, fn) => { const el = document.getElementById(id); if (el) el.onclick = fn; };
  on("roll", () => send("roll"));
  on("skip", () => send("skip"));
  on("end", () => send("end_turn"));
  on("bankrupt", () => { if (confirm("Точно оголосити банкрутство? Ви вибуваєте з гри.")) send("bankrupt"); });
  on("emergency", () => send("emergency_loan"));
  on("jail-pay", () => send("jail_pay"));
  on("jail-wait", () => send("jail_wait"));
  on("buy-dream", () => send("buy_dream"));
  on("newgame", leave);
  document.querySelectorAll("[data-choose]").forEach((b) => (b.onclick = () => {
    const i = Number(b.dataset.choose);
    const q = document.getElementById("qty" + i);
    send("choose", { option: i, qty: q ? Number(q.value) : 0 });
  }));
  document.querySelectorAll("[data-loan]").forEach((b) => (b.onclick = () => send("take_loan", { amount: Number(b.dataset.loan) })));
}

// Верхня смужка на телефоні: гроші завжди перед очима.
function mbarHTML() {
  const s = state;
  const my = s.players.find((p) => p.id === me);
  const goal = my.track === "inner"
    ? `<div class="progress"><div style="width:${Math.min(100, Math.round((my.passive / s.rules.exit_passive) * 100))}%"></div></div>`
    : `<small class="gold">🚀 друге коло</small>`;
  return `<span class="dot" style="background:${my.color}"></span>
    <div class="mb-cash ${my.cash < 0 ? "neg" : ""}">${money(my.cash)} ₴</div>
    <div class="mb-col"><small class="muted">за коло</small><b class="${my.payday >= 0 ? "pos" : "neg"}">${signed(my.payday)}</b></div>
    <div class="mb-col mb-goal"><small class="muted">пасив ${money(my.passive)} / ${money(s.rules.exit_passive)}</small>${goal}</div>`;
}

// ---------- бокова панель ----------
function sideHTML() {
  const s = state;
  const my = s.players.find((p) => p.id === me);
  const myTurn = s.turn_player === me && s.status === "playing";
  const dream = s.dreams.find((d) => d.id === my.dream_id);
  const assetExp = my.assets.reduce((a, x) => a + x.expense, 0);
  const progress = Math.min(100, Math.round((my.passive / s.rules.exit_passive) * 100));
  const buyer = s.pending && s.pending.buyer;
  const stockValue = Object.entries(my.stocks).reduce((a, [t, q]) => a + q * s.prices[t], 0);

  const finance = `<div class="panel">
    <h3><span>Мої фінанси</span><span>${esc(my.profession)}</span></h3>
    <div class="cash ${my.cash < 0 ? "neg" : ""}">${money(my.cash)} ₴</div>
    <div class="stmt" style="margin-top:8px">
      ${my.track === "inner" ? `<span>Зарплата</span><span class="pos">${signed(my.salary)}</span>` : ""}
      <span>Пасивний дохід</span><span class="pos">${signed(my.passive)}</span>
      ${my.track === "inner" ? `<span>Витрати на життя</span><span class="neg">−${money(my.base_expense)}</span>` : ""}
      ${assetExp ? `<span>Утримання активів</span><span class="neg">−${money(assetExp)}</span>` : ""}
      ${my.loan_payment ? `<span>Платіж за кредитом</span><span class="neg">−${money(my.loan_payment)}</span>` : ""}
      <span class="total">Дохід за коло</span><span class="total ${my.payday >= 0 ? "pos" : "neg"}">${signed(my.payday)}</span>
    </div>
    ${my.track === "inner" ? `<div class="progress"><div style="width:${progress}%"></div></div>
      <small class="muted">До другого кола: пасивний ${money(my.passive)} з ${money(s.rules.exit_passive)}</small>`
      : `<p class="gold" style="margin:8px 0 0">🚀 Ви на другому колі! Мета — ${dream ? dream.icon + " " + esc(dream.title) + " (" + money(dream.price) + ")" : "мрія"}</p>`}
    ${dream && my.track === "inner" ? `<p class="muted" style="margin:6px 0 0">Мрія: ${dream.icon} ${esc(dream.title)}</p>` : ""}
  </div>`;

  const assets = `<div class="panel"><h3><span>Мої активи</span><span>${my.assets.length}</span></h3>
    ${my.assets.length ? `<div class="list">${my.assets.map((a) => {
      const price = s.sale_prices[a.id];
      const hot = buyer && buyer.kind === a.kind;
      return `<div class="li"><div class="t"><b>${esc(a.title)}</b><small>${esc(a.kind_name)} · дохід ${signed(a.income)}${a.expense ? " · утримання −" + money(a.expense) : ""}</small></div>
        ${myTurn ? `<button class="small ${hot ? "primary" : ""}" data-sell-asset="${a.id}" title="${hot ? "Покупець пропонує підвищену ціну" : "Терміновий продаж зі знижкою"}">Продати ${money(price)}</button>` : ""}</div>`;
    }).join("")}</div>` : `<span class="muted">Поки немає. Купуйте бізнес і нерухомість на полях «Інвестиції».</span>`}
  </div>`;

  const stocks = `<div class="panel"><h3><span>Акції</span><span>${stockValue ? "вартість " + money(stockValue) : ""}</span></h3>
    <div class="tickers">${Object.entries(s.prices).map(([t, p]) => `<div><b>${t}</b> ${money(p)}<br><small class="muted">${esc(s.stock_names[t])}</small></div>`).join("")}</div>
    ${Object.keys(my.stocks).length ? `<div class="list" style="margin-top:8px">${Object.entries(my.stocks).map(([t, q]) => `
      <div class="li"><div class="t"><b>${t}</b> × ${q}<small>${money(q * s.prices[t])}</small></div>
      ${myTurn ? `<input type="number" min="1" max="${q}" value="${q}" id="sq-${t}"><button class="small" data-sell-stock="${t}">Продати</button>` : ""}</div>`).join("")}</div>` : ""}
  </div>`;

  const loan = my.loan ? `<div class="panel"><h3><span>Кредит</span><span class="neg">${money(my.loan)}</span></h3>
    <div class="row"><span style="flex:1" class="muted">Платіж ${money(my.loan_payment)} за коло</span>
    ${myTurn ? `<button class="small" data-repay="${Math.min(s.rules.loan_step, my.loan)}" ${my.cash >= Math.min(s.rules.loan_step, my.loan) ? "" : "disabled"}>Погасити ${money(Math.min(s.rules.loan_step, my.loan))}</button>
      <button class="small green" data-repay="${my.loan}" ${my.cash >= my.loan ? "" : "disabled"}>Усе</button>` : ""}</div></div>` : "";

  const others = s.players.filter((p) => p.id !== me);
  const othersHTML = others.length ? `<div class="panel others"><h3>Суперники</h3><div class="list">${others.map((p) => `
    <div class="li ${p.connected ? "" : "offline"}"><span class="dot" style="background:${p.color};margin-top:3px"></span>
      <div class="t"><b>${esc(p.name)}</b>${p.bankrupt ? " ☠️" : ""}${p.jail ? " 🚔" : ""} <small>${esc(p.profession)} · ${p.track === "inner" ? "1 коло" : "🚀 2 коло"}${p.connected ? "" : " · офлайн"}</small></div>
      <div style="text-align:right">${money(p.cash)} ₴<br><small class="pos">пасив ${signed(p.passive)}</small></div></div>`).join("")}</div></div>` : "";

  const log = `<div class="panel"><h3>Журнал</h3><div class="log" id="log">${s.log.slice().reverse().map((l) => `<div class="k-${l.k}">${esc(l.t)}</div>`).join("")}</div></div>`;
  return finance + assets + stocks + loan + othersHTML + log;
}

function bindSide() {
  document.querySelectorAll("[data-sell-asset]").forEach((b) => (b.onclick = () => send("sell_asset", { asset_id: Number(b.dataset.sellAsset) })));
  document.querySelectorAll("[data-sell-stock]").forEach((b) => (b.onclick = () => {
    const t = b.dataset.sellStock;
    send("sell_stock", { ticker: t, qty: Number(document.getElementById("sq-" + t).value) });
  }));
  document.querySelectorAll("[data-repay]").forEach((b) => (b.onclick = () => send("repay_loan", { amount: Number(b.dataset.repay) })));
}

// ---------- збирання екрана ----------
function renderGame() {
  if (!document.getElementById("board")) {
    app.innerHTML = `<div class="game"><div class="mbar" id="mbar"></div>
      <div class="play"><div class="board" id="board"></div><div class="action" id="action"></div></div>
      <div class="side" id="side"></div></div>`;
    Object.keys(keys).forEach((k) => delete keys[k]);
    document.getElementById("board").onclick = (e) => {
      const c = e.target.closest(".cell");
      if (c && isPhone()) toast(c.title, "info");
    };
  }
  const board = document.getElementById("board");
  const bkey = JSON.stringify([state.players.map((p) => [displayPos(p), p.bankrupt]), state.turn_player, me]);
  if (keys.board !== bkey) { board.innerHTML = boardHTML(); keys.board = bkey; keys.center = null; }
  const my = state.players.find((p) => p.id === me);
  const ckey = JSON.stringify([state.emergency_loan, state.pending, state.phase, state.status, state.turn_player, my.cash, my.passive, !!anim, anim && anim.rolling, state.last_roll]);
  if (keys.center !== ckey) {
    const { head, action } = centerHTML();
    const actionEl = document.getElementById("action");
    if (isPhone()) {
      document.getElementById("center").innerHTML = head;
      actionEl.innerHTML = action;
      const mine = state.turn_player === me && !anim && action;
      if (mine && actionEl.getBoundingClientRect().bottom > innerHeight) actionEl.scrollIntoView({ block: "end", behavior: "smooth" });
    } else {
      document.getElementById("center").innerHTML = head + action;
      actionEl.innerHTML = "";
    }
    bindCenter();
    keys.center = ckey;
  }
  const mkey = JSON.stringify([my.cash, my.payday, my.passive, my.track]);
  if (keys.mbar !== mkey) { document.getElementById("mbar").innerHTML = mbarHTML(); keys.mbar = mkey; }
  const skey = JSON.stringify([state.players, state.prices, state.log.length, state.log.at(-1), state.turn_player, state.pending && state.pending.buyer, state.sale_prices]);
  if (keys.side !== skey) { document.getElementById("side").innerHTML = sideHTML(); bindSide(); keys.side = skey; }
}

// Анімація кидка: кубик крутиться, потім фішка йде клітинка за клітинкою.
async function animateRoll(roll) {
  const p = state.players.find((x) => x.id === roll.player);
  const len = roll.track === "inner" ? state.board.inner.length : state.board.outer.length;
  anim = { pid: roll.player, track: roll.track, pos: roll.from, rolling: true };
  renderGame();
  const spin = setInterval(() => { keys.center = null; renderGame(); }, 90);
  await new Promise((r) => setTimeout(r, speed().spin));
  clearInterval(spin);
  anim.rolling = false;
  const steps = roll.to === undefined ? roll.value : (roll.to - roll.from + len) % len || roll.value;
  for (let i = 1; i <= steps; i++) {
    anim.pos = (roll.from + i) % len;
    renderGame();
    await new Promise((r) => setTimeout(r, speed().step));
  }
  anim = null;
  keys.center = null;
  if (p) renderGame();
}

// ---------- старт ----------
if (session) connect(); else renderHome();
