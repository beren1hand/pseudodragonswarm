"use strict";
// pds-nexus-console — read + drive one worker deliberation room. Polls the canonical thread log
// and renders it (shared with the read-only reader), shows seat status, and dispatches operator
// tasks into the seats' live desk sessions. No thread selector: this page IS one room.

const $ = (s) => document.querySelector(s);
const logEl = $("#log"), followEl = $("#follow"), statusEl = $("#status");
const seatsEl = $("#seats"), chipsEl = $("#chips"), toastEl = $("#toast");
const taskEl = $("#task"), sendEl = $("#send");

marked.setOptions({ breaks: true, gfm: true, headerIds: false, mangle: false });

let nextIndex = 0;          // log lines already rendered
let members = [];           // [{name, display, live, busy, tagged}]
const selected = new Set(); // seats the operator will dispatch to (defaults to all, once known)
let selInit = false;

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
  const safe = rebuilt.replace(/</g, "&lt;").replace(/>/g, "&gt;");
  return marked.parse(safe);
}
function nearBottom() { return (logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight) < 120; }

function renderMsg(m) {
  if (m.kind === "system") {
    const d = document.createElement("div");
    d.className = "system";
    d.textContent = m.text.replace(/^=+\s*|\s*=+$/g, "");
    return d;
  }
  if (m.kind === "tag") {
    const d = document.createElement("div");
    d.className = "tag";
    const who = document.createElement("span"); who.className = "who"; who.textContent = m.speaker;
    const to = document.createElement("span"); to.className = "to"; to.textContent = " → " + m.targets + ": ";
    const task = document.createElement("span"); task.className = "task"; task.textContent = m.text;
    d.append(who, to, task);
    return d;
  }
  const c = colourFor(m.speaker);
  const wrap = document.createElement("div"); wrap.className = "msg";
  const who = document.createElement("div"); who.className = "who"; who.style.color = c;
  who.innerHTML = `${escapeHtml(m.speaker)} <span class="idx">#${m.i}</span>`;
  const body = document.createElement("div"); body.className = "body";
  body.style.setProperty("--who", c);
  body.innerHTML = renderMarkdown(m.text);
  wrap.append(who, body);
  return wrap;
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
    statusEl.textContent = `${data.total} messages`;
    statusEl.style.color = "";
  } catch (e) {
    statusEl.textContent = "disconnected — retrying";
    statusEl.style.color = "#f7768e";
  }
}

function renderSeats() {
  seatsEl.innerHTML = "";
  for (const m of members) {
    const s = document.createElement("span");
    s.className = "seat" + (m.live ? " live" : "") + (m.busy ? " busy" : "") + (m.tagged ? " tagged" : "");
    s.title = m.busy ? "working…" : m.tagged ? "queued" : m.live ? "ready" : "asleep (will wake on dispatch)";
    const dot = document.createElement("span"); dot.className = "dot";
    s.append(dot, document.createTextNode(m.display + (m.busy ? " · working" : "")));
    seatsEl.appendChild(s);
  }
}

function renderChips() {
  chipsEl.innerHTML = "";
  for (const m of members) {
    const c = document.createElement("span");
    c.className = "chip" + (selected.has(m.name) ? " on" : "");
    c.textContent = m.display;
    c.onclick = () => { selected.has(m.name) ? selected.delete(m.name) : selected.add(m.name); renderChips(); };
    chipsEl.appendChild(c);
  }
}

async function pollState() {
  try {
    const r = await fetch("/api/state", { cache: "no-store" });
    const st = await r.json();
    members = st.members || [];
    if (!selInit && members.length) { members.forEach((m) => selected.add(m.name)); selInit = true; renderChips(); }
    renderSeats();
  } catch (e) { /* leave last-known seats */ }
}

let sending = false;
async function send() {
  const task = taskEl.value.trim();
  if (!task || sending) return;
  const mentions = [...selected].map((n) => "@" + n).join(" ");
  const text = mentions ? `${mentions} ${task}` : task;   // no chips selected -> server routes to whole room
  sending = true; sendEl.disabled = true; toastEl.textContent = "";
  try {
    const r = await fetch("/api/dispatch", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
    });
    const res = await r.json();
    if (res.ok) {
      taskEl.value = "";
      toastEl.textContent = "→ dispatched to " + (res.targets || []).join(", ");
      setTimeout(() => (toastEl.textContent = ""), 4000);
      pollMessages(); pollState();
    } else {
      toastEl.textContent = "not sent: " + (res.error || "error");
    }
  } catch (e) {
    toastEl.textContent = "send failed — " + e;
  } finally {
    sending = false; sendEl.disabled = false; taskEl.focus();
  }
}

sendEl.addEventListener("click", send);
taskEl.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
});

(function start() {
  pollMessages().then(() => (logEl.scrollTop = logEl.scrollHeight));
  pollState();
  setInterval(pollMessages, 1500);
  setInterval(pollState, 2500);
  taskEl.focus();
})();
