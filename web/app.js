// R&R Assistant web UI: upload a paper + reviews, write your thoughts while the agent integrates
// the reviews into issues, then work through each issue in its own chat.
// Talks to the backend only via its HTTP API (BACKEND_URL in config.js; see README "API").
// No build step, no libraries. Escape ALL text from the API with esc() before putting it in HTML.
"use strict";

const API = window.BACKEND_URL;
const MAX_FILE_MB = 10; // keep in sync with backend documents.py
const MAX_REVIEWS = 10;
const OVERARCHING = "Overarching";
const BUSY = ["extracting", "ranking"];

const state = {
  projects: [], // GET /api/projects
  project: null, // GET /api/projects/{id}
  tab: OVERARCHING,
  issueId: null,
  turns: [], // the open issue's chat
  stream: null, // the reply being streamed: { text }
  sending: false,
  models: { default: null, models: [] },
  model: localStorage.getItem("rnr.model") || null,
};
const $ = (sel) => document.querySelector(sel);

// --- Helpers -------------------------------------------------------------------------------
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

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

// POST and read a newline-delimited JSON stream, calling onEvent for each event.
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
  toast.timer = setTimeout(() => t.classList.remove("show"), 5000);
}

function when(iso) {
  return new Date(iso).toLocaleString(undefined,
    { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

// Minimal, safe markdown for the agent's replies (model output may contain anything): every
// piece is escaped first; only tags produced here are added.
function inline(text) {
  return esc(text)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
}

function markdown(text) {
  const out = [];
  let list = null;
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
    } else if ((m = line.match(/^\s*(\d+)[.)]\s+(.*)/))) {
      flushPara(); flushQuote();
      if (list !== "ol") { flushList(); out.push(`<ol start="${Number(m[1])}">`); list = "ol"; }
      out.push(`<li>${inline(m[2])}</li>`);
    } else {
      flushList(); flushQuote(); para.push(line);
    }
  }
  flushAll();
  return out.join("");
}

// The passage with the part that belongs to this issue marked.
function highlighted(passage, highlight) {
  const i = highlight ? passage.toLowerCase().indexOf(highlight.toLowerCase()) : -1;
  if (i < 0) return esc(passage);
  const end = i + highlight.length;
  return `${esc(passage.slice(0, i))}<mark>${esc(passage.slice(i, end))}</mark>${esc(passage.slice(end))}`;
}

function readBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1] || "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

// --- Backend status, sign-in, models -------------------------------------------------------
async function checkBackend() {
  const pill = $("#statusPill");
  try {
    const [, auth, modelList] = await Promise.all(
      [api("/health"), api("/auth/status"), api("/api/models")]);
    state.models = modelList;
    pill.className = "pill";
    pill.textContent = "Connected";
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
    pill.textContent = "Backend not reachable";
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
  localStorage.setItem("rnr.model", state.model);
};

// --- Sidebar: projects ---------------------------------------------------------------------
async function loadProjects() {
  try {
    state.projects = await api("/api/projects");
  } catch (err) {
    toast(`Could not load projects: ${err.message}`);
  }
  const id = state.project?.id;
  $("#projList").innerHTML = state.projects.length ? state.projects.map((p) => `
    <div class="proj ${p.id === id ? "active" : ""}">
      <button class="open" data-open="${esc(p.id)}">
        <div class="name">${esc(p.title)}</div>
        <div class="when">${esc(when(p.created_at))}${BUSY.includes(p.status) ? " · working" : ""}</div></button>
      <button class="del" data-delete="${esc(p.id)}" title="Delete">✕</button>
    </div>`).join("") : '<div class="muted" style="padding:0 8px">No projects yet.</div>';
}

$("#projList").onclick = (e) => {
  const open = e.target.closest("[data-open]");
  const del = e.target.closest("[data-delete]");
  if (del) deleteProject(del.dataset.delete);
  else if (open && !state.sending) openProject(open.dataset.open);
};

async function deleteProject(id) {
  const p = state.projects.find((x) => x.id === id);
  if (!confirm(`Delete "${p?.title || "this project"}" and all its chats? This cannot be undone.`)) return;
  try {
    await api(`/api/projects/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (id === state.project?.id) showUpload();
    await loadProjects();
  } catch (err) {
    toast(`Could not delete: ${err.message}`);
  }
}

$("#newProjectBtn").onclick = () => { if (!state.sending) showUpload(); };

// --- New project: upload -------------------------------------------------------------------
function reviewRow(n) {
  return `<div class="reviewrow">
    <select data-role><option>Reviewer</option><option>AE</option><option>SE</option></select>
    <input type="text" data-label value="Reviewer ${n}" placeholder="Label" />
    <input type="file" data-file accept=".pdf,.docx,.txt,.md" />
    <button type="button" class="del" data-remove title="Remove">✕</button></div>`;
}

function showUpload() {
  state.project = null;
  state.issueId = null;
  localStorage.removeItem("rnr.project");
  $("#crumb").textContent = "New project";
  loadProjects();
  $("#main").innerHTML = `<div class="form">
    <div class="card"><h2>Start a revise &amp; resubmit</h2>
      <p class="muted">Upload your paper and the review reports (PDF, Word or text). The agent will
      integrate the reports into issues, by section of the paper. Mark the editors' (AE / SE)
      reports: they weigh more.</p>
      <label class="field">Title <input type="text" id="title" placeholder="Defaults to the paper's file name" /></label>
    </div>
    <div class="card"><h3>The paper</h3>
      <input type="file" id="paperFile" accept=".pdf,.docx,.txt,.md" /></div>
    <div class="card"><h3>Review reports</h3>
      <div id="reviewRows" style="display:flex;flex-direction:column;gap:8px">${reviewRow(1)}</div>
      <div class="row" style="justify-content:space-between">
        <button type="button" class="btn small" id="addReview">+ Add a report</button>
        <button type="button" class="btn primary" id="startBtn">Start</button></div>
    </div></div>`;

  $("#addReview").onclick = () => {
    const rows = $("#reviewRows");
    if (rows.children.length >= MAX_REVIEWS) return toast(`At most ${MAX_REVIEWS} reports`);
    rows.insertAdjacentHTML("beforeend", reviewRow(rows.children.length + 1));
  };
  $("#reviewRows").onclick = (e) => {
    if (e.target.closest("[data-remove]") && $("#reviewRows").children.length > 1) {
      e.target.closest(".reviewrow").remove();
    }
  };
  $("#reviewRows").onchange = (e) => { // AE/SE: label it so, unless the user typed a label
    const role = e.target.closest("[data-role]");
    if (!role) return;
    const label = role.parentElement.querySelector("[data-label]");
    if (role.value !== "Reviewer" && /^Reviewer \d+$/.test(label.value)) label.value = role.value;
  };
  $("#startBtn").onclick = createProject;
}

async function fileData(input) {
  const file = input.files[0];
  if (!file) return null;
  if (file.size > MAX_FILE_MB * 1024 * 1024) throw new Error(`${file.name} is larger than ${MAX_FILE_MB} MB`);
  return { filename: file.name, data: await readBase64(file) };
}

async function createProject() {
  const btn = $("#startBtn");
  try {
    const paper = await fileData($("#paperFile"));
    if (!paper) return toast("Choose the paper first");
    const reviews = [];
    for (const row of document.querySelectorAll(".reviewrow")) {
      const file = await fileData(row.querySelector("[data-file]"));
      if (file) {
        reviews.push({ ...file, role: row.querySelector("[data-role]").value,
          label: row.querySelector("[data-label]").value.trim() });
      }
    }
    if (!reviews.length) return toast("Add at least one review report");
    btn.disabled = true;
    btn.textContent = "Uploading...";
    const project = await api("/api/projects", { method: "POST",
      body: JSON.stringify({ title: $("#title").value, model: state.model, paper, reviews }) });
    await openProject(project.id);
  } catch (err) {
    toast(err.message);
    btn.disabled = false;
    btn.textContent = "Start";
  }
}

// --- Project view --------------------------------------------------------------------------
async function openProject(id) {
  try {
    state.project = await api(`/api/projects/${encodeURIComponent(id)}`);
  } catch (err) {
    if (err.status !== 404) toast(`Could not open the project: ${err.message}`);
    return showUpload();
  }
  localStorage.setItem("rnr.project", id);
  state.tab = OVERARCHING;
  state.issueId = null;
  $("#crumb").textContent = state.project.title;
  $("#main").innerHTML = `<div id="banner"></div><div id="notesBox"></div>
    <div id="tabs" class="tabs"></div>
    <div class="board"><div class="issuelist" id="issueList"></div>
      <div class="panel" id="panel"></div></div>`;
  renderNotes();
  renderProject();
  loadProjects();
  poll();
}

// While the agent works, refresh every few seconds (the notes and the chat are left alone).
function poll() {
  clearTimeout(poll.timer);
  if (!state.project || !BUSY.includes(state.project.status)) return;
  poll.timer = setTimeout(async () => {
    const id = state.project?.id;
    try {
      const fresh = await api(`/api/projects/${encodeURIComponent(id)}`);
      if (state.project?.id !== id) return;
      state.project = fresh;
      renderProject();
      if (!BUSY.includes(fresh.status)) loadProjects();
    } catch { /* try again */ }
    poll();
  }, 3000);
}

function renderNotes() {
  const p = state.project;
  const open = !p.notes || BUSY.includes(p.status) ? "open" : "";
  $("#notesBox").innerHTML = `<details class="card" ${open}>
    <summary>Your thoughts on the reviews</summary>
    <p class="muted">Which concerns matter most to you? Which do you disagree with or find
    minor? The agent uses this to rank the issues - your view, not the reviewers', decides
    what you find important.</p>
    <textarea id="notes" rows="6" placeholder="E.g. The sample concern of R2 is the key one. I disagree with R1 on the theory - we already discuss it in section 2...">${esc(p.notes)}</textarea>
    <div class="row"><button class="btn primary" id="saveNotes">Save and re-rank</button></div>
  </details>`;
  $("#saveNotes").onclick = saveNotes;
}

async function saveNotes() {
  try {
    state.project = await api(`/api/projects/${encodeURIComponent(state.project.id)}/notes`,
      { method: "PUT", body: JSON.stringify({ notes: $("#notes").value }) });
    toast(state.project.status === "extracting"
      ? "Saved. The ranking will use your thoughts once the issues are ready."
      : "Saved. Re-ranking the issues...");
    renderProject();
    poll();
  } catch (err) {
    toast(`Could not save: ${err.message}`);
  }
}

function issuesIn(tab) {
  return state.project.issues.filter((i) => i.section === tab);
}

function renderProject() {
  const p = state.project;
  const minutes = Math.floor((Date.now() - new Date(p.created_at)) / 60000);
  const banner = {
    extracting: `The agent is reading the paper and the reports and integrating them into issues (working for ${minutes} min; a full paper takes about 3-8 minutes). Meanwhile, write down your own thoughts on the reviews below.`,
    ranking: "Ranking the issues with your thoughts...",
    error: `Something went wrong: ${p.error}`,
  }[p.status];
  $("#banner").innerHTML = banner
    ? `<div class="banner ${p.status === "error" ? "bad" : ""}">${esc(banner)}</div>` : "";

  const tabs = [OVERARCHING, ...p.sections];
  $("#tabs").classList.toggle("hidden", !p.issues.length);
  $("#tabs").innerHTML = tabs.map((t) =>
    `<button class="tab ${t === state.tab ? "active" : ""}" data-tab="${esc(t)}">${esc(t)} (${issuesIn(t).length})</button>`).join("");

  const list = issuesIn(state.tab);
  $("#issueList").innerHTML = list.length ? list.map((i) => `
    <button class="issue ${i.id === state.issueId ? "active" : ""}" data-issue="${i.id}">
      <span class="rank" title="Rank ${i.rank} (score ${i.score})">${i.rank}</span>
      <span><div class="t">${esc(i.title)}</div><div class="meta">
        ${[...new Set(i.sources.map((s) => s.report))].map((r) => {
          const role = i.sources.find((s) => s.report === r).role;
          return `<span class="badge ${role === "Reviewer" ? "" : "editor"}">${esc(r)}</span>`;
        }).join("")}
        ${i.author_view ? `<span class="badge ${i.author_view}">you: ${i.author_view} important</span>` : ""}
        ${i.chat_started ? '<span class="badge less">in progress</span>' : ""}
      </div></span></button>`).join("")
    : `<div class="empty">${p.issues.length ? "No issues in this part." : BUSY.includes(p.status) ? "Issues appear here when the agent is done." : ""}</div>`;
  renderIssueInfo();
}

$("#main").addEventListener("click", (e) => {
  const tab = e.target.closest("[data-tab]");
  const issue = e.target.closest("[data-issue]");
  if (tab) { state.tab = tab.dataset.tab; renderProject(); }
  if (issue && !state.sending) openIssue(Number(issue.dataset.issue));
});

// --- Issue panel and chat ------------------------------------------------------------------
function currentIssue() {
  return state.project?.issues.find((i) => i.id === state.issueId) || null;
}

function renderIssueInfo() {
  const i = currentIssue();
  const panel = $("#panel");
  if (!i) {
    panel.innerHTML = '<div class="empty" style="margin:auto">Choose an issue to work on it.</div>';
    return;
  }
  if (!$("#issueInfo")) {
    panel.innerHTML = `<div class="issueinfo" id="issueInfo"></div>
      <div class="chat"><div class="messages" id="messages"></div>
        <form class="composer" id="composer">
          <textarea id="message" rows="3" placeholder="Your view... (Enter to send, Shift+Enter for a new line)"></textarea>
          <button class="btn primary" type="submit" id="sendBtn">Send</button></form></div>`;
    $("#composer").onsubmit = (e) => { e.preventDefault(); send(); };
    $("#message").onkeydown = (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
    };
  }
  const unverified = '<span class="badge warn" title="Not found word for word in the source - check it">not verbatim?</span>';
  $("#issueInfo").innerHTML = `
    <h2>#${i.rank} · ${esc(i.title)}</h2>
    <div class="meta" style="display:flex;gap:6px;flex-wrap:wrap;font-size:11px">
      <span class="badge">${esc(i.section)}</span><span class="badge">severity ${i.severity}/5</span>
      <span class="badge" title="severity x source weight x your weight">score ${i.score}</span>
      ${i.author_view ? `<span class="badge ${i.author_view}">you: ${i.author_view} important</span>` : ""}</div>
    <h4>Summary</h4><p class="summary">${esc(i.summary)}</p>
    ${i.author_note ? `<p class="summary muted"><em>Your view: ${esc(i.author_note)}</em></p>` : ""}
    <h4>What the reports say</h4>
    ${i.sources.map((s) => `<div class="quote ${s.role === "Reviewer" ? "" : "editor"}">
      <div class="who"><span class="badge ${s.role === "Reviewer" ? "" : "editor"}">${esc(s.report)}</span>${s.verified ? "" : unverified}</div>
      "${highlighted(s.passage, s.highlight)}"</div>`).join("")}
    ${i.paper_quote ? `<h4>In the paper</h4><div class="quote">"${esc(i.paper_quote)}" ${i.paper_quote_verified ? "" : unverified}</div>` : ""}`;
}

async function openIssue(id) {
  state.issueId = id;
  state.turns = [];
  $("#panel").innerHTML = "";
  renderProject();
  try {
    state.turns = await api(`/api/projects/${encodeURIComponent(state.project.id)}/issues/${id}/chat`);
  } catch (err) {
    toast(`Could not load the chat: ${err.message}`);
  }
  renderChat();
}

function renderChat() {
  const box = $("#messages");
  if (!box) return;
  if (!state.turns.length && !state.stream) {
    box.innerHTML = `<div class="yourturn"><strong>Your take first</strong>
      How do you understand this concern, and what would you do about it? The AI will then tell
      you whether it reads the reviewers the same way, give its own view and challenge yours.</div>`;
  } else {
    box.innerHTML = state.turns.map((t) => t.role === "user"
      ? `<div class="bubble user"><div class="who">You</div>${esc(t.content)}</div>`
      : `<div class="bubble bot"><div class="who">AI</div>${markdown(t.content)}</div>`).join("")
      + (state.stream ? `<div class="bubble bot" id="streamBubble">${streamInner()}</div>` : "");
  }
  box.scrollTop = box.scrollHeight;
  $("#sendBtn").disabled = state.sending;
}

function streamInner() {
  return `<div class="who">AI</div>${state.stream.text ? markdown(state.stream.text) : '<span class="dots">Thinking</span>'}`;
}

// Redraw the streaming bubble at most every 30 ms (setTimeout, not requestAnimationFrame:
// rAF doesn't fire in some embedded browser panes).
let streamTimer = 0;
function updateStream() {
  if (streamTimer) return;
  streamTimer = setTimeout(() => {
    streamTimer = 0;
    const bubble = $("#streamBubble");
    if (!bubble || !state.stream) return;
    const box = $("#messages");
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
    bubble.innerHTML = streamInner();
    if (atBottom) box.scrollTop = box.scrollHeight;
  }, 30);
}

async function send() {
  const input = $("#message");
  const message = input.value.trim();
  if (!message || state.sending) return;
  const projectId = state.project.id;
  const issueId = state.issueId;
  state.turns.push({ role: "user", content: message });
  state.sending = true;
  state.stream = { text: "" };
  input.value = "";
  renderChat();

  let failure = null;
  try {
    await apiStream(`/api/projects/${encodeURIComponent(projectId)}/issues/${issueId}/chat/stream`,
      { message, model: state.model }, (ev) => {
        if (ev.type === "text") state.stream.text += ev.text;
        else if (ev.type === "error") failure = ev.message;
        updateStream();
      });
  } catch (err) {
    failure = err.status === 401 ? `Sign in first: ${err.message}` : err.message;
  }
  clearTimeout(streamTimer);
  streamTimer = 0;
  const reply = state.stream.text;
  state.sending = false;
  state.stream = null;
  if (failure) {
    state.turns.pop(); // not saved: give the message back to send again
    input.value = message;
    toast(failure);
  } else {
    state.turns.push({ role: "assistant", content: reply });
    const issue = currentIssue();
    if (issue && !issue.chat_started) { issue.chat_started = true; renderProject(); }
  }
  renderChat();
}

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
    $("#main").innerHTML = `<div class="card center"><h2>Backend not reachable</h2>
      <p>Start the app with <code>docker compose up</code> or <code>start.bat</code> (the backend
      runs at ${esc(API)}), then reload this page.</p>
      <button class="btn" data-reload>Reload</button></div>`;
    return;
  }
  if (auth.required && (!auth.signed_in || !auth.plan_usage_granted)) {
    const back = encodeURIComponent(location.origin + location.pathname);
    const consent = auth.signed_in ? "&consent=true" : "";
    $("#main").innerHTML = `<div class="card center"><h2>Sign in with ChatGPT</h2>
      <p>${auth.signed_in ? "This app wasn't allowed to use your ChatGPT plan. Sign in again and allow it."
        : "The agents run on your ChatGPT plan. Sign in to start (or set an API-key model in .env)."}</p>
      <a class="btn primary" href="${esc(auth.login_url)}?return_to=${back}${consent}">Sign in with ChatGPT</a></div>`;
    return;
  }
  renderModels();
  const saved = localStorage.getItem("rnr.project");
  if (saved) await openProject(saved);
  else showUpload();
}

start();
