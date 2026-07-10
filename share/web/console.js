"use strict";
// pds-nexus-console — read + drive one worker deliberation room. Polls the canonical thread log and
// renders it (shared with the reader), shows seat status, lists the project's documents in a
// collapsible right sidebar, and dispatches an ORDERED round-robin (drag the lineup, tick who's in,
// pick the lap count) into the seats.

const $ = (s) => document.querySelector(s);
const logEl = $("#log"), followEl = $("#follow"), statusEl = $("#status");
const seatsEl = $("#seats"), pillsEl = $("#pills"), toastEl = $("#toast");
const taskEl = $("#task"), sendEl = $("#send"), roundsEl = $("#rounds"), roundWord = $("#roundword");
const docsSidebar = $("#docsSidebar"), docsTab = $("#docsTab"), docsList = $("#docsList"), docsCount = $("#docsCount");
const procEl = $("#processing");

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

// Copy to clipboard. navigator.clipboard needs a secure context (https/localhost); the console is
// plain http on the tailnet, so fall back to a hidden-textarea execCommand on the click gesture.
function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
  return new Promise((resolve, reject) => {
    const ta = document.createElement("textarea");
    ta.value = text; ta.setAttribute("readonly", "");
    ta.style.position = "fixed"; ta.style.top = "-1000px"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    let ok = false; try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    document.body.removeChild(ta);
    ok ? resolve() : reject(new Error("copy blocked"));
  });
}
function flashCopied(btn) {
  btn.textContent = "Copied ✓"; btn.classList.add("done");
  setTimeout(() => { btn.textContent = "Copy"; btn.classList.remove("done"); }, 1300);
}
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
  linkifyDocs(body);
  const tools = document.createElement("div"); tools.className = "msgtools";
  const copyBtn = document.createElement("button"); copyBtn.type = "button"; copyBtn.className = "copybtn";
  copyBtn.textContent = "Copy"; copyBtn.title = "Copy this message to the clipboard";
  const raw = m.text.replace(/ {2,}/g, "\n");        // the un-flattened markdown the bot wrote
  copyBtn.addEventListener("click", () => {
    copyText(raw).then(() => flashCopied(copyBtn))
      .catch(() => { copyBtn.textContent = "Copy failed"; setTimeout(() => (copyBtn.textContent = "Copy"), 1500); });
  });
  tools.appendChild(copyBtn);
  wrap.append(who, body, tools); return wrap;
}

let polling = false;
async function pollMessages() {
  if (polling) return;                 // a manual poll (after send) must not race the interval → dupes
  polling = true;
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
    let head = "";
    if (running && active && active.rounds) head = `● Round ${active.round}/${active.rounds} · Turn ${active.turn}/${active.turns} · `;
    else if (running) head = "● Round running · ";
    statusEl.textContent = head + `${data.total} messages`;
    statusEl.style.color = running ? "#e0af68" : "";
  } catch (e) {
    statusEl.textContent = "Disconnected — retrying"; statusEl.style.color = "#f7768e";
  } finally {
    polling = false;
  }
}

// ---- header seat status (live / busy) ----
function renderSeats() {
  seatsEl.innerHTML = "";
  for (const m of members) {
    const s = document.createElement("span");
    s.className = "seat" + (m.live ? " live" : "") + (m.busy ? " busy" : "");
    s.title = m.busy ? "Taking its turn…" : m.live ? "Ready" : "Asleep (resumes on dispatch)";
    const dot = document.createElement("span"); dot.className = "dot";
    s.append(dot, document.createTextNode(m.display + (m.busy ? " · turn" : "")));
    seatsEl.appendChild(s);
  }
}

// ---- the round-robin lineup: number + checkbox + name; drag to reorder ----
let dragFrom = null;
function renderPills() {
  pillsEl.innerHTML = "";
  const on = lineup.filter((x) => x.on);
  lineup.forEach((p, i) => {
    const el = document.createElement("span");
    el.className = "pill" + (p.on ? " on" : " off");
    el.draggable = true;
    const ord = p.on ? (on.indexOf(p) + 1) : "";
    const cb = document.createElement("input");
    cb.type = "checkbox"; cb.className = "tog"; cb.checked = p.on; cb.title = "include in the round";
    cb.addEventListener("click", (e) => e.stopPropagation());
    cb.addEventListener("change", () => { p.on = cb.checked; renderPills(); });
    const num = document.createElement("span"); num.className = "ord"; num.textContent = ord;
    const grip = document.createElement("span"); grip.className = "grip"; grip.textContent = "::";
    const nm = document.createElement("span"); nm.className = "nm"; nm.textContent = p.display;
    el.append(num, grip, nm, cb);              // [1 :: name ☑] — number, handle, name, checkbox (far right)
    el.addEventListener("dragstart", (e) => { dragFrom = i; el.classList.add("drag"); e.dataTransfer.effectAllowed = "move"; });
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
    syncActive(st.active);
    if (!lineupInit && members.length) {
      lineup = members.map((m) => ({ name: m.name, display: m.display, on: true }));
      lineupInit = true; renderPills();
    }
    renderSeats();
    sendEl.disabled = running;
    sendEl.textContent = running ? "Running…" : "Send";
  } catch (e) { /* keep last-known */ }
}

// ---- live "processing" indicator for the seat mid-turn ----
let active = null;   // {display, elapsedBase, hbBase} in Date.now() terms; re-synced each state poll
function fmtDur(s) { const m = Math.floor(s / 60), ss = s % 60; return m + ":" + String(ss).padStart(2, "0"); }
function syncActive(a) {
  if (!a || !a.bot) { active = null; return; }
  active = {
    display: a.display || a.bot,
    round: a.round, rounds: a.rounds, turn: a.turn, turns: a.turns,
    elapsedBase: Date.now() - (a.elapsed || 0) * 1000,
    hbBase: (a.heartbeat == null) ? null : Date.now() - a.heartbeat * 1000,
  };
}
function tickProcessing() {   // called every 1s so the timer counts smoothly between state polls
  if (!active) { procEl.classList.add("hidden"); return; }
  procEl.classList.remove("hidden");
  const el = Math.max(0, Math.floor((Date.now() - active.elapsedBase) / 1000));
  let hb = "";
  if (active.hbBase != null) {
    const s = Math.max(0, Math.floor((Date.now() - active.hbBase) / 1000));
    const c = s < 25 ? "#9ece6a" : s < 75 ? "#e0af68" : "#f7768e";        // fresh · slowing · maybe stuck
    const word = s < 25 ? "Confirmed" : s < 75 ? "Quiet" : "No change";
    hb = ` · <span class="hbeat" style="color:${c}">${word} ${s}s ago</span>`;
  }
  procEl.innerHTML = `<span class="dot"></span><b>${escapeHtml(active.display)}</b> — Processing for ${fmtDur(el)}${hb}`;
}

// ---- inline file references -> reveal in the docs sidebar (don't open the file itself) ----
const MDREF = /^[\w][\w./-]*\.md$/;
function linkifyDocs(body) {
  body.querySelectorAll("code").forEach((c) => {
    const t = c.textContent.trim();
    if (MDREF.test(t) && !c.classList.contains("docref")) {
      c.classList.add("docref");
      c.title = "Show in Documents";
      c.addEventListener("click", (e) => { e.preventDefault(); openDocRef(t); });
    }
  });
}
async function openDocRef(ref) {
  docsSidebar.classList.remove("collapsed");     // reveal the sidebar
  await pollDocs();                              // refresh so a just-created file is present
  const base = ref.split("/").pop();
  let match = null;
  docsList.querySelectorAll(".docitem").forEach((it) => {
    const p = it.dataset.path || "";
    if (p === ref || p.endsWith("/" + ref) || p.split("/").pop() === base) match = it;
  });
  if (match) {
    match.scrollIntoView({ block: "nearest", behavior: "smooth" });
    match.classList.remove("hl"); void match.offsetWidth; match.classList.add("hl");   // restart the flash
    setTimeout(() => match.classList.remove("hl"), 1800);
  }
}

// ---- documents sidebar ----
docsTab.addEventListener("click", () => docsSidebar.classList.toggle("collapsed"));
function recency(ts) {
  const s = Math.max(0, Math.floor(Date.now() / 1000 - ts));
  const abs = new Date(ts * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  if (s < 3600)   return { c: "#9ece6a", age: s < 90 ? "just now" : Math.floor(s / 60) + "m ago", abs };   // green  <1h
  if (s < 86400)  return { c: "#e0af68", age: Math.floor(s / 3600) + "h ago", abs };                       // amber  <1d
  if (s < 604800) return { c: "#7aa2f7", age: Math.floor(s / 86400) + "d ago", abs };                      // blue   <1wk
  return { c: "#8a91a0", age: Math.floor(s / 86400) + "d ago", abs };                                       // grey   older
}
async function pollDocs() {
  try {
    const docs = await (await fetch("/api/docs", { cache: "no-store" })).json();  // server sorts newest-first
    docsCount.textContent = docs.length + " · newest first";
    docsList.innerHTML = "";
    if (!docs.length) { docsList.innerHTML = '<div class="docsempty">No documents yet</div>'; return; }
    for (const d of docs) {
      const r = recency(d.mtime);
      const a = document.createElement("a");
      a.className = "docitem"; a.href = "/doc?path=" + encodeURIComponent(d.path);
      a.target = "_blank"; a.rel = "noopener"; a.style.borderLeftColor = r.c; a.dataset.path = d.path;
      a.innerHTML =
        `<div class="nm">${escapeHtml(d.name)}</div>` +
        `<div class="meta"><span class="age" style="color:${r.c}">${r.age}</span>` +
        `<span class="where">${escapeHtml(r.abs)}</span>` +
        `<span class="sz">${escapeHtml(d.dir)}/ · ${(d.size / 1024).toFixed(1)}kb</span></div>`;
      docsList.appendChild(a);
    }
  } catch (e) { /* leave last-known */ }
}

// ---- rounds dropdown ----
for (let n = 1; n <= 6; n++) {
  const o = document.createElement("option"); o.value = n; o.textContent = n; roundsEl.appendChild(o);
}
roundsEl.addEventListener("change", () => { roundWord.textContent = roundsEl.value === "1" ? "Round" : "Rounds"; });

// ---- dispatch ----
let sending = false;
async function send() {
  const task = taskEl.value.trim();
  if (!task || sending || running) return;
  const order = lineup.filter((p) => p.on).map((p) => p.name);
  if (!order.length) { toastEl.textContent = "Tick at least one seat"; return; }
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
      toastEl.textContent = "Not sent: " + (res.error || "error");
    }
  } catch (e) {
    toastEl.textContent = "Send failed — " + e;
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
  setInterval(tickProcessing, 1000);   // smooth timer + heartbeat between state polls
  taskEl.focus();
})();
