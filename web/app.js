// Web UI: conversation list, chat with streamed replies, model picker, sign-in, file upload.
// Talks to the backend only via its HTTP API (BACKEND_URL in config.js; see README "API").
// No build step, no libraries. Escape ALL text from the API with esc() before putting it in HTML.
"use strict";

const API = window.BACKEND_URL;
const MAX_FILES = 5; // keep in sync with backend files.py
const MAX_FILE_MB = 10;

const state = {
  conversations: [], // from GET /api/conversations
  conversationId: localStorage.getItem("agent.conversation") || null,
  turns: [], // the open conversation: [{ role, content, attachments }]
  models: { default: null, models: [] }, // from GET /api/models
  model: localStorage.getItem("agent.model") || null,
  pending: [], // files picked for the next message: [{ filename, media_type, data }]
  sending: false,
  stream: null, // the reply being streamed: { text, tools }
};
const $ = (sel) => document.querySelector(sel);

// --- Helpers -------------------------------------------------------------------------------
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// fetch() that throws a readable Error (with .status) for HTTP errors.
async function apiFetch(path, options = {}) {
  const resp = await fetch(API + path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const body = await resp.json();
      detail = Array.isArray(body.detail) ? body.detail.map((d) => d.msg).join("; ") : body.detail;
    } catch { /* not JSON */ }
    const err = new Error(`${detail} (${resp.status})`);
    err.status = resp.status;
    throw err;
  }
  return resp;
}

async function api(path, options = {}) {
  const resp = await apiFetch(path, options);
  return resp.status === 204 ? null : resp.json();
}

// POST and read a newline-delimited JSON stream, calling onEvent for each event as it arrives.
async function apiStream(path, body, onEvent) {
  const resp = await apiFetch(path, { method: "POST", body: JSON.stringify(body) });
  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
    const lines = buffer.split("\n");
    buffer = lines.pop();
    for (const line of lines) if (line.trim()) onEvent(JSON.parse(line));
    if (done) break;
  }
  if (buffer.trim()) onEvent(JSON.parse(buffer));
}

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.remove("show"), 4000);
}

function when(iso) {
  return new Date(iso).toLocaleString(undefined, {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
}

// Minimal, safe markdown for the agent's replies (model output may contain anything). Links are
// found in the RAW text first; every piece is escaped on its own, and no pattern ever runs over
// HTML this code produced.
const LINK = /\[([^\]\n]+)\]\((https?:\/\/[^)\s]+)\)|(https?:\/\/[^\s<>()"']+[^\s<>()"'.,;:!?])/g;

function emphasis(text) { // text -> escaped HTML with `code`, **bold**, *italic*; no attributes
  return esc(text)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
}

function inline(text) {
  let html = "";
  let last = 0;
  for (const m of String(text).matchAll(LINK)) {
    const [whole, label, mdUrl, bareUrl] = m;
    const url = mdUrl || bareUrl;
    html += emphasis(text.slice(last, m.index));
    html += `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${emphasis(label || url)}</a>`;
    last = m.index + whole.length;
  }
  return html + emphasis(text.slice(last));
}

function markdown(text) {
  const out = [];
  let list = null; // "ul" | "ol"
  let quote = [];
  let para = [];
  const flushPara = () => { if (para.length) out.push(`<p>${para.map(inline).join("<br>")}</p>`); para = []; };
  const flushList = () => { if (list) out.push(`</${list}>`); list = null; };
  const flushQuote = () => { if (quote.length) out.push(`<blockquote>${quote.map(inline).join("<br>")}</blockquote>`); quote = []; };
  const flushAll = () => { flushPara(); flushList(); flushQuote(); };
  for (const raw of String(text).split("\n")) {
    const line = raw.trimEnd();
    let m;
    if (!line.trim()) { flushAll(); continue; }
    if ((m = line.match(/^\s*(#{1,4})\s+(.*)/))) {
      flushAll(); out.push(`<h${m[1].length + 1}>${inline(m[2])}</h${m[1].length + 1}>`);
    } else if ((m = line.match(/^\s*>\s?(.*)/))) {
      flushPara(); flushList(); quote.push(m[1]);
    } else if ((m = line.match(/^\s*[-*]\s+(.*)/))) {
      flushPara(); flushQuote();
      if (list !== "ul") { flushList(); out.push("<ul>"); list = "ul"; }
      out.push(`<li>${inline(m[1])}</li>`);
    } else if ((m = line.match(/^\s*\d+[.)]\s+(.*)/))) {
      flushPara(); flushQuote();
      if (list !== "ol") { flushList(); out.push("<ol>"); list = "ol"; }
      out.push(`<li>${inline(m[1])}</li>`);
    } else {
      flushList(); flushQuote(); para.push(line);
    }
  }
  flushAll();
  return out.join("");
}

// --- Backend status, sign-in, models -------------------------------------------------------
async function checkBackend() {
  const pill = $("#statusPill");
  try {
    const [, auth, modelList] = await Promise.all(
      [api("/health"), api("/auth/status"), api("/api/models")]);
    state.models = modelList;
    pill.className = "pill";
    pill.textContent = "● Connected";
    const box = $("#authBox");
    if (auth.required && auth.signed_in) {
      box.innerHTML = 'Signed in with ChatGPT · <button id="signOut">Sign out</button>';
      $("#signOut").onclick = async () => { await api("/auth/logout", { method: "POST" }); location.reload(); };
    } else if (!auth.required) {
      box.textContent = "Using API keys from .env";
    }
    return auth;
  } catch {
    pill.className = "pill bad";
    pill.textContent = "● Backend not reachable";
    return null;
  }
}

function renderModels() {
  const ids = state.models.models.map((m) => m.id);
  if (!ids.includes(state.model)) state.model = state.models.default;
  $("#modelSelect").innerHTML = state.models.models.map((m) =>
    `<option value="${esc(m.id)}" ${m.id === state.model ? "selected" : ""}>${esc(m.label)}</option>`).join("");
}

$("#modelSelect").onchange = (e) => {
  state.model = e.target.value;
  localStorage.setItem("agent.model", state.model);
};

// --- Sidebar: conversations ----------------------------------------------------------------
async function loadConversations() {
  try {
    state.conversations = await api("/api/conversations");
  } catch (err) {
    toast(`Could not load conversations: ${err.message}`);
  }
  renderSidebar();
}

function renderSidebar() {
  const list = $("#convList");
  if (!state.conversations.length) {
    list.innerHTML = '<div class="emptylist">No conversations yet.</div>';
    return;
  }
  list.innerHTML = state.conversations.map((c) => `
    <div class="conv ${c.conversation_id === state.conversationId ? "active" : ""}">
      <button class="open" data-open="${esc(c.conversation_id)}">
        <div class="name">${esc(c.title || "Untitled")}</div>
        <div class="when">${esc(when(c.updated_at))}</div></button>
      <button class="del" data-delete="${esc(c.conversation_id)}" title="Delete">✕</button>
    </div>`).join("");
}

$("#convList").onclick = (e) => {
  const open = e.target.closest("[data-open]");
  const del = e.target.closest("[data-delete]");
  if (del) deleteConversation(del.dataset.delete);
  else if (open && !state.sending) openConversation(open.dataset.open);
};

function setConversation(id) {
  state.conversationId = id;
  if (id) localStorage.setItem("agent.conversation", id);
  else localStorage.removeItem("agent.conversation");
  const conv = state.conversations.find((c) => c.conversation_id === id);
  $("#crumb").textContent = conv ? conv.title || "Untitled" : "New chat";
  renderSidebar();
}

async function openConversation(id) {
  try {
    const detail = await api(`/api/conversations/${encodeURIComponent(id)}`);
    state.turns = detail.messages;
    setConversation(id);
  } catch (err) {
    if (err.status !== 404) toast(`Could not open the conversation: ${err.message}`);
    state.turns = [];
    setConversation(null);
  }
  renderChat();
}

function newChat() {
  if (state.sending) return;
  state.turns = [];
  setConversation(null);
  renderChat();
  $("#messageInput").focus();
}
$("#newChatBtn").onclick = newChat;

async function deleteConversation(id) {
  const conv = state.conversations.find((c) => c.conversation_id === id);
  if (!confirm(`Delete "${conv?.title || "this conversation"}"? This cannot be undone.`)) return;
  try {
    await api(`/api/conversations/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (id === state.conversationId) newChat();
    await loadConversations();
  } catch (err) {
    toast(`Could not delete: ${err.message}`);
  }
}

// --- Chat ----------------------------------------------------------------------------------
function fileChips(names) {
  return names?.length
    ? `<div class="files">${names.map((n) => `<span class="filechip">📎 ${esc(n)}</span>`).join("")}</div>` : "";
}

function streamBubbleInner() {
  const st = state.stream;
  const tools = st.tools.map((name) => `<div class="toolnote">🔧 Using tool: ${esc(name)}</div>`).join("");
  const body = st.text ? markdown(st.text) + '<span class="caret"></span>' : '<span class="dots">Thinking</span>';
  return `<div class="bmeta">Agent</div>${tools}${body}`;
}

function renderChat() {
  const win = $("#chatWindow");
  if (!state.turns.length && !state.stream) {
    win.innerHTML = `<div class="welcome"><h2>What can I help with?</h2>
      <p>Ask anything, or attach files with ＋. The example agent has two placeholder tools
      (current time, dice) - replace them with your own in <code>backend/src/agent_backend/tools/</code>.</p></div>`;
  } else {
    win.innerHTML = state.turns.map((t) => t.role === "user"
      ? `<div class="bubble user"><div class="bmeta">You</div>${esc(t.content)}${fileChips(t.attachments)}</div>`
      : `<div class="bubble bot"><div class="bmeta">Agent</div>${markdown(t.content)}</div>`).join("")
      + (state.stream ? `<div class="bubble bot" id="streamBubble">${streamBubbleInner()}</div>` : "");
  }
  win.scrollTop = win.scrollHeight;
  $("#sendBtn").disabled = !!state.sending;
}

// Redraw only the streaming bubble, keeping the view at the bottom unless the user scrolled up.
// Pieces arrive many times a second: redraw at most every 30 ms. (setTimeout, not
// requestAnimationFrame: rAF doesn't fire in some embedded/background browser panes.)
let streamTimer = 0;
function updateStreamBubble() {
  if (streamTimer) return;
  streamTimer = setTimeout(() => {
    streamTimer = 0;
    const bubble = $("#streamBubble");
    if (!bubble || !state.stream) return;
    const win = $("#chatWindow");
    const atBottom = win.scrollHeight - win.scrollTop - win.clientHeight < 40;
    bubble.innerHTML = streamBubbleInner();
    if (atBottom) win.scrollTop = win.scrollHeight;
  }, 30);
}

async function send() {
  const input = $("#messageInput");
  const message = input.value.trim();
  const attachments = state.pending;
  if ((!message && !attachments.length) || state.sending) return;
  const startedIn = state.conversationId;
  state.turns.push({ role: "user", content: message, attachments: attachments.map((a) => a.filename) });
  state.sending = true;
  state.stream = { text: "", tools: [] };
  input.value = "";
  state.pending = [];
  renderPending();
  renderChat();

  let failure = null;
  let conversationId = startedIn;
  try {
    await apiStream("/api/chat/stream",
      { message, conversation_id: startedIn, model: state.model, attachments }, (ev) => {
        if (ev.type === "conversation") conversationId = ev.conversation_id;
        else if (ev.type === "text") state.stream.text += ev.text;
        else if (ev.type === "tool") state.stream.tools.push(ev.name);
        else if (ev.type === "error") failure = ev.message;
        updateStreamBubble();
      });
  } catch (err) {
    failure = err.status === 401 ? `Sign in first: ${err.message}` : err.message;
  }
  clearTimeout(streamTimer);
  streamTimer = 0;
  state.sending = false;
  state.stream = null;
  if (failure) {
    state.turns.pop(); // not saved by the backend: give the message back to send again
    input.value = message;
    state.pending = attachments;
    renderPending();
    renderChat();
    toast(failure);
    return;
  }
  await loadConversations();
  await openConversation(conversationId); // show it as saved (same as after a reload)
}

$("#composer").onsubmit = (e) => { e.preventDefault(); send(); };
$("#messageInput").onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
};

// --- File upload ---------------------------------------------------------------------------
function readBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1] || "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

function renderPending() {
  $("#attachments").innerHTML = state.pending.map((a, i) =>
    `<span class="filechip">📎 ${esc(a.filename)}<button type="button" data-unattach="${i}" title="Remove">✕</button></span>`).join("");
}

$("#attachments").onclick = (e) => {
  const btn = e.target.closest("[data-unattach]");
  if (!btn) return;
  state.pending.splice(Number(btn.dataset.unattach), 1);
  renderPending();
};

$("#fileInput").onchange = async (e) => {
  for (const file of e.target.files) {
    if (state.pending.length >= MAX_FILES) { toast(`At most ${MAX_FILES} files per message`); break; }
    if (file.size > MAX_FILE_MB * 1024 * 1024) { toast(`${file.name} is larger than ${MAX_FILE_MB} MB`); continue; }
    state.pending.push({ filename: file.name, media_type: file.type || null, data: await readBase64(file) });
  }
  e.target.value = "";
  renderPending();
};

// Buttons marked data-reload reload the page (no inline handlers: see the CSP in index.html).
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-reload]")) location.reload();
});

// --- Start ---------------------------------------------------------------------------------
async function start() {
  const params = new URLSearchParams(location.search);
  if (params.has("signed_in")) toast("Signed in with ChatGPT");
  if (params.has("auth_error")) toast(`Sign-in failed: ${params.get("auth_error")}`);
  if (location.search) history.replaceState(null, "", location.pathname + location.hash);

  const auth = await checkBackend();
  if (!auth) {
    $("#main").innerHTML = `<div class="card"><h2>Backend not reachable</h2>
      <p>Start the app with <code>start.bat</code> (the backend runs at ${esc(API)}), then reload this page.</p>
      <button class="btn" data-reload>Reload</button></div>`;
    return;
  }
  if (auth.required && (!auth.signed_in || !auth.plan_usage_granted)) {
    const back = encodeURIComponent(location.origin + location.pathname);
    const consent = auth.signed_in ? "&consent=true" : "";
    $("#main").innerHTML = `<div class="card"><h2>Sign in with ChatGPT</h2>
      <p>${auth.signed_in ? "This app wasn't allowed to use your ChatGPT plan. Sign in again and allow it."
        : "The agent runs on your ChatGPT plan. Sign in to start (or set an API-key model in .env)."}</p>
      <a class="btn primary" href="${esc(auth.login_url)}?return_to=${back}${consent}">Sign in with ChatGPT</a></div>`;
    return;
  }
  renderModels();
  await loadConversations();
  if (state.conversationId) await openConversation(state.conversationId);
  else renderChat();
}

start();
