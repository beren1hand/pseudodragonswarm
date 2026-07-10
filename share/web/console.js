"use strict";
// pds-nexus-console — read + drive one worker deliberation room. Polls the canonical thread log and
// renders it (shared with the reader), shows seat status, lists the project's documents as links,
// and dispatches an ORDERED round-robin (drag the lineup, pick the lap count) into the seats.

const $ = (s) => document.querySelector(s);
const logEl = $("#log"), followEl = $("#follow"), statusEl = $("#status");
const seatsEl = $("#seats"), pillsEl = $("#pills"), toastEl = $("#toast");
const taskEl = $("#task"), sendEl = $("#send"), roundsEl = $("#rounds"), roundWord = $("#roundword");
const docsBtn = $("#docsBtn"), docsPanel = $("#docsPanel"), docsCount = $("#docsCount");

marked.setOptions({ breaks: true, gfm: true, headerIds: false, mangle: false });

let nextIndex = 0;          // log lines already rendered
let members = [];           // [{name, display, live, busy}]
let lineup = [];            // ordered [{name, display, on}] — the round-robin plan
let lineupInit = false, running = false;

// stable per-speaker colour (matches the reader)
const PALETTE = ["#7aa2f7", "#9ece6a", "#bb9af7", "#e0af68", "#7dcfff", "#f7768e", "#73daca", "#ff9e64"];
function colourFor(name) {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
  return PALETTE[h % PALETTE.length];
}
function escapeHtml(s) { return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }
function renderMarkdown(text) {
  const rebuilt = text.replace(/ {2,}/g, "\n");            // the log flattens newlines to space-runs
  return marked.parse(rebuilt.replace(/</g, "&lt;").replace(/>/g, "&gt;"));
}
function nearBottom() { return (logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight) < 120; }

function renderMsg(m) {
  if (m.kind === "system") {
    const d = document.createElement("div"); d.className = "system";
    d.textContent = m.text.replace(/^=+\s*|\s*=+$/g, ""); return d;
  }
  if (m.kind === "tag") {
    const d = document.createElement("div"); d.className = "tag";
    const who = document.createElement("span"); who.className = "who"; who.textContent = m.speaker;
    const to = document.createElement("span"); to.className = "to"; to.textContent = " → " + m.targets + ": ";
    const task = document.createElement("span"); task.className = "task"; task.textContent = m.text;
    d.append(who, to, task); return d;
  }
  const c = colourFor(m.speaker);
  const wrap = document.createElement("div"); wrap.className = "msg";
  const who = document.createElement("div"); who.className = "who"; who.style.color = c;
  who.innerHTML = `${escapeHtml(m.speaker)} <span class="idx">#${m.i}</span>`;
  const body = document.createElement("div"); body.className = "body";
  body.style.setProperty("--who", c); body.innerHTML = renderMarkdown(m.text);
  wrap.append(who, body); return wrap;
}

async function pollMessages() {
  try {
    const r = await fetch(`/api/messages?since=${nextIndex}`, { cache: "no-store" });
    const data = await r.json();
    if (data.messages.length) {
      const follow = followEl.checked && nearBottom();
      const frag = document.createDocumentFragment();
      for (const m of data.messages) frag.appendChild(renderMsg(m));
      logEl.appendChild(frag);
      nextIndex = data.total;
      if (follow) logEl.scrollTop = logEl.scrollHeight;
    }
    statusEl.textContent = (running ? "● round running · " : "") + `${data.total} messages`;
    statusEl.style.color = running ? "#e0af68" : "";
  } catch (e) {
    statusEl.textContent = "disconnected — retrying"; statusEl.style.color = "#f7768e";
  }
}

// ---- header seat status (live / busy) ----
function renderSeats() {
  seatsEl.innerHTML = "";
  for (const m of members) {
    const s = document.createElement("span");
    s.className = "seat" + (m.live ? " live" : "") + (m.busy ? " busy" : "");
    s.title = m.busy ? "taking its turn…" : m.live ? "ready" : "asleep (resumes on dispatch)";
    const dot = document.createElement("span"); dot.className = "dot";
    s.append(dot, document.createTextNode(m.display + (m.busy ? " · turn" : "")));
    seatsEl.appendChild(s);
  }
}

// ---- the round-robin lineup: drag to reorder, click to sit out ----
let dragFrom = null, didDrag = false;
function renderPills() {
  pillsEl.innerHTML = "";
  lineup.forEach((p, i) => {
    const el = document.createElement("span");
    el.className = "pill" + (p.on ? "" : " off");
    el.draggable = true;
    const on = lineup.filter((x) => x.on);
    const ord = p.on ? (on.indexOf(p) + 1) : "";
    el.innerHTML = `<span class="grip">⠿</span>${escapeHtml(p.display)}` + (p.on && on.length > 1 ? ` <span class="ord">${ord}</span>` : "");
    el.addEventListener("click", () => { if (didDrag) { didDrag = false; return; } p.on = !p.on; renderPills(); });
    el.addEventListener("dragstart", (e) => { dragFrom = i; didDrag = true; el.classList.add("drag"); e.dataTransfer.effectAllowed = "move"; });
    el.addEventListener("dragend", () => el.classList.remove("drag"));
    el.addEventListener("dragover", (e) => e.preventDefault());
    el.addEventListener("drop", (e) => {
      e.preventDefault();
      if (dragFrom === null || dragFrom === i) return;
      const [moved] = lineup.splice(dragFrom, 1);
      lineup.splice(i, 0, moved);
      dragFrom = null; renderPills();
    });
    pillsEl.appendChild(el);
  });
}

async function pollState() {
  try {
    const st = await (await fetch("/api/state", { cache: "no-store" })).json();
    members = st.members || [];
    running = !!st.running;
    if (!lineupInit && members.length) {
      lineup = members.map((m) => ({ name: m.name, display: m.display, on: true }));
      lineupInit = true; renderPills();
    }
    renderSeats();
    sendEl.disabled = running;
    sendEl.textContent = running ? "running…" : "send";
  } catch (e) { /* keep last-known */ }
}

// ---- documents ----
function fmtAge(ts) {
  const s = Math.max(0, Math.floor(Date.now() / 1000 - ts));
  if (s < 90) return "just now";
  if (s < 3600) return Math.floor(s / 60) + "m ago";
  if (s < 86400) return Math.floor(s / 3600) + "h ago";
  return Math.floor(s / 86400) + "d ago";
}
async function pollDocs() {
  try {
    const docs = await (await fetch("/api/docs", { cache: "no-store" })).json();
    docsCount.textContent = `docs (${docs.length})`;
    docsPanel.innerHTML = "";
    if (!docs.length) { docsPanel.innerHTML = '<div class="empty">no documents yet</div>'; return; }
    for (const d of docs) {
      const a = document.createElement("a");
      a.className = "doc"; a.href = "/doc?path=" + encodeURIComponent(d.path); a.target = "_blank"; a.rel = "noopener";
      a.innerHTML = `<span class="nm">${escapeHtml(d.name)}</span>` +
        `<span class="meta"> — ${escapeHtml(d.dir)}/ · ${(d.size/1024).toFixed(1)}kb · ${fmtAge(d.mtime)}</span>`;
      docsPanel.appendChild(a);
    }
  } catch (e) { /* leave last-known */ }
}
docsBtn.addEventListener("click", () => docsPanel.classList.toggle("open"));
document.addEventListener("click", (e) => {
  if (!docsPanel.contains(e.target) && e.target !== docsBtn && !docsBtn.contains(e.target)) docsPanel.classList.remove("open");
});

// ---- rounds dropdown ----
for (let n = 1; n <= 6; n++) {
  const o = document.createElement("option"); o.value = n; o.textContent = n; roundsEl.appendChild(o);
}
roundsEl.addEventListener("change", () => { roundWord.textContent = roundsEl.value === "1" ? "round" : "rounds"; });

// ---- dispatch ----
let sending = false;
async function send() {
  const task = taskEl.value.trim();
  if (!task || sending || running) return;
  const order = lineup.filter((p) => p.on).map((p) => p.name);
  if (!order.length) { toastEl.textContent = "pick at least one seat"; return; }
  const rounds = parseInt(roundsEl.value, 10) || 1;
  sending = true; sendEl.disabled = true; toastEl.textContent = "";
  try {
    const res = await (await fetch("/api/dispatch", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: task, order, rounds }),
    })).json();
    if (res.ok) {
      taskEl.value = "";
      const p = res.plan || {};
      toastEl.textContent = `→ ${(p.lineup || order).join(" → ")}${(p.rounds > 1) ? " ×" + p.rounds : ""}`;
      setTimeout(() => (toastEl.textContent = ""), 5000);
      pollMessages(); pollState();
    } else {
      toastEl.textContent = "not sent: " + (res.error || "error");
    }
  } catch (e) {
    toastEl.textContent = "send failed — " + e;
  } finally {
    sending = false; sendEl.disabled = running; taskEl.focus();
  }
}
sendEl.addEventListener("click", send);
taskEl.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });

(function start() {
  pollMessages().then(() => (logEl.scrollTop = logEl.scrollHeight));
  pollState(); pollDocs();
  setInterval(pollMessages, 1500);
  setInterval(pollState, 2500);
  setInterval(pollDocs, 6000);
  taskEl.focus();
})();
