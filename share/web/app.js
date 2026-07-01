"use strict";
// pds-nexus-web reader — poll the thread log, render markdown, follow the tail. Read-only.

const $ = (s) => document.querySelector(s);
const logEl = $("#log"), threadSel = $("#thread"), followEl = $("#follow"), statusEl = $("#status");

marked.setOptions({ breaks: true, gfm: true, headerIds: false, mangle: false });

let thread = location.hash.slice(1) || "";
let nextIndex = 0;   // how many log lines we've already rendered
let timer = null;

// A palette keyed by speaker, so each nick keeps a stable colour.
const PALETTE = ["#7aa2f7", "#9ece6a", "#bb9af7", "#e0af68", "#7dcfff", "#f7768e", "#73daca", "#ff9e64"];
function colourFor(name) {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
  return PALETTE[h % PALETTE.length];
}

// The log flattens newlines to runs of spaces; rebuild line breaks, then neutralise raw HTML
// (trusted bots, but belt-and-braces on localhost) and let marked render the markdown.
function renderMarkdown(text) {
  const rebuilt = text.replace(/ {2,}/g, "\n");
  const safe = rebuilt.replace(/</g, "&lt;").replace(/>/g, "&gt;");
  return marked.parse(safe);
}

function nearBottom() {
  return (logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight) < 120;
}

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
  const wrap = document.createElement("div");
  wrap.className = "msg";
  const who = document.createElement("div");
  who.className = "who";
  who.style.color = c;
  who.innerHTML = `${escapeHtml(m.speaker)} <span class="idx">#${m.i}</span>`;
  const body = document.createElement("div");
  body.className = "body";
  body.style.setProperty("--who", c);
  body.innerHTML = renderMarkdown(m.text);
  wrap.append(who, body);
  return wrap;
}

function escapeHtml(s) { return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }

async function poll() {
  if (!thread) return;
  try {
    const r = await fetch(`/api/messages?thread=${encodeURIComponent(thread)}&since=${nextIndex}`, { cache: "no-store" });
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

function switchThread(name) {
  thread = name;
  location.hash = name;
  nextIndex = 0;
  logEl.innerHTML = "";
  poll().then(() => { logEl.scrollTop = logEl.scrollHeight; });
}

async function loadThreads() {
  const r = await fetch("/api/threads", { cache: "no-store" });
  const threads = await r.json();
  threadSel.innerHTML = "";
  for (const t of threads) {
    const o = document.createElement("option");
    o.value = t.name;
    o.textContent = `${t.name} (${t.count})`;
    threadSel.appendChild(o);
  }
  if (!thread || !threads.some((t) => t.name === thread)) {
    thread = threads.length ? threads[0].name : "";
  }
  threadSel.value = thread;
}

threadSel.addEventListener("change", () => switchThread(threadSel.value));

(async function start() {
  await loadThreads();
  if (thread) switchThread(thread);
  timer = setInterval(poll, 1500);
})();
