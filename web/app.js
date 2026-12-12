// R&R Assistant web UI: upload a paper + reviews, write your thoughts while the agent integrates
// the reviews into issues, then work through each issue in its own chat.
// Talks to the backend only via its HTTP API (BACKEND_URL in config.js; see README "API").
// No build step, no libraries. Escape ALL text from the API with esc() before putting it in HTML.
"use strict";

const API = window.BACKEND_URL;
const MAX_FILE_MB = 10; // keep in sync with backend documents.py
const MAX_REVIEWS = 10;
const OVERARCHING = "Overarching";
const FOCUS = "Tackle first"; // the tab with the issues ticked to tackle first
const BUSY = ["extracting"];

const state = {
  projects: [], // GET /api/projects
  project: null, // GET /api/projects/{id}
  tab: OVERARCHING,
  issueId: null,
  turns: [], // the open issue's chat
  stream: null, // the reply being streamed: { text }
  sending: false,
  models: { default: null, models: [] }, // GET /api/models
  model: localStorage.getItem("rnr.model") || null, // last model chosen for a new project
  chatModel: null, // model chosen in the chat; null: the project's model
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
      reports.</p>
      <label class="field">Title <input type="text" id="title" placeholder="Defaults to the paper's file name" /></label>
      <label class="field" style="margin-top:10px">Model that integrates the reviews
        <select id="modelPick" class="select">${modelOptions(state.model)}</select></label>
    </div>
    <div class="card"><h3>All files at once</h3>
      <p class="muted">Select the paper and all review reports together. They are sorted by file
      name (e.g. "AE", "SE", "Reviewer 2", "R3"); check the result below before you start.</p>
      <input type="file" id="allFiles" multiple accept=".pdf,.docx,.txt,.md" /></div>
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
  $("#allFiles").onchange = (e) => fillFromFiles([...e.target.files]);
  $("#startBtn").onclick = createProject;
}

// Guess from a file name what it is: the paper, or a report by AE / SE / a reviewer.
function hasWord(name, word) {
  return new RegExp(`(^|[^a-z])${word}([^a-z]|$)`, "i").test(name);
}

function guessFile(name) {
  const n = name.replace(/\.[^.]+$/, "");
  if (/paper|manuscript|submission|article/i.test(n)) return { kind: "paper" };
  if (hasWord(n, "ae") || /associate.?editor/i.test(n)) return { kind: "review", role: "AE" };
  if (hasWord(n, "se") || /senior.?editor/i.test(n)) return { kind: "review", role: "SE" };
  const num = n.match(/(?:reviewer|referee|review|r)[ _-]?(\d+)/i);
  if (num || /review|referee|report|comment|decision/i.test(n)) {
    return { kind: "review", role: "Reviewer", number: num && Number(num[1]) };
  }
  return { kind: "unknown" };
}

function setFile(input, file) {
  const dt = new DataTransfer();
  dt.items.add(file);
  input.files = dt.files;
}

// Put the chosen files in the form: one paper, one row per report (the user can still fix it).
function fillFromFiles(files) {
  if (!files.length) return;
  const guesses = files.map((f) => ({ file: f, ...guessFile(f.name) }));
  const paper = guesses.find((g) => g.kind === "paper") || guesses.find((g) => g.kind === "unknown");
  const reports = guesses.filter((g) => g !== paper)
    .map((g) => (g.kind === "unknown" ? { ...g, role: "Reviewer" } : g));
  if (reports.length > MAX_REVIEWS) return toast(`At most ${MAX_REVIEWS} reports`);
  if (paper) setFile($("#paperFile"), paper.file);

  const rows = $("#reviewRows");
  rows.innerHTML = "";
  const used = new Set();
  let next = Math.max(0, ...reports.map((r) => r.number || 0)) + 1; // for unnumbered reviewers
  for (const r of reports) {
    const base = r.role !== "Reviewer" ? r.role : `Reviewer ${r.number || next++}`;
    let label = base;
    for (let k = 2; used.has(label); k++) label = `${base} (${k})`; // labels must be unique
    used.add(label);
    rows.insertAdjacentHTML("beforeend", reviewRow(1));
    const row = rows.lastElementChild;
    row.querySelector("[data-role]").value = r.role;
    row.querySelector("[data-label]").value = label;
    setFile(row.querySelector("[data-file]"), r.file);
  }
  if (!reports.length) rows.innerHTML = reviewRow(1);
  toast(`${paper ? `Paper: ${paper.file.name}. ` : "No paper found - choose it below. "}${reports.length} report(s). Check the roles below.`);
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
    state.model = $("#modelPick").value;
    localStorage.setItem("rnr.model", state.model);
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
  state.tab = state.project.issues.some((i) => i.focused_at) ? FOCUS : OVERARCHING;
  state.issueId = null;
  $("#crumb").textContent = state.project.title;
  $("#main").innerHTML = `<div id="progress"></div><div id="notesBox"></div>
    <div id="tabs" class="tabs"></div>
    <div class="board"><div class="issuelist" id="issueList"></div>
      <div class="panel" id="panel"></div></div>`;
  if (thoughtsStep()) renderNotes();
  renderProject();
  loadProjects();
  poll();
}

// Step 1 of a project: the author writes their thoughts on the reviews (required) and presses
// Next. Only then come the issues - even if the agent finished long before.
function thoughtsStep() {
  return !state.project.notes;
}

// While the agent works: redraw the progress every second, ask the backend every 3 seconds
// (what the author is typing - thoughts or chat - is left alone).
function poll(tick = 0) {
  clearTimeout(poll.timer);
  if (!state.project || !BUSY.includes(state.project.status)) return;
  poll.timer = setTimeout(async () => {
    const id = state.project?.id;
    if (tick % 3 === 2) {
      try {
        const fresh = await api(`/api/projects/${encodeURIComponent(id)}`);
        if (state.project?.id !== id) return;
        state.project = fresh;
        renderProject();
        if (!BUSY.includes(fresh.status)) return loadProjects();
      } catch { /* try again */ }
    } else {
      renderProgress();
    }
    poll(tick + 1);
  }, 1000);
}

function duration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function renderProgress() {
  const p = state.project;
  const box = $("#progress");
  if (!box) return;
  if (p.status === "error") {
    box.innerHTML = `<div class="banner bad">Something went wrong: ${esc(p.error)}</div>`;
    return;
  }
  if (p.status !== "extracting") { box.innerHTML = ""; return; }
  const pr = p.progress;
  const elapsed = (Date.now() - new Date(pr.started_at || p.created_at)) / 1000;
  const estimate = pr.estimate_seconds || 180;
  const left = estimate - elapsed;
  const percent = pr.stage >= 3 ? 98 : Math.min(95, (elapsed / estimate) * 100);
  const steps = pr.stage_labels.map((label, n) => {
    const done = n + 1 < pr.stage;
    const now = n + 1 === pr.stage;
    return `<span class="step ${done ? "done" : now ? "now" : ""}">${done ? "✓" : n + 1}. ${esc(label)}</span>`;
  }).join("");
  box.innerHTML = `<div class="card progress">
    <div class="progresshead"><strong>Stage ${pr.stage} of ${pr.stages}: ${esc(pr.stage_label)}</strong>
      <span>${duration(elapsed)} elapsed · ${left > 0 ? `about ${duration(left)} left` : "taking longer than expected, still working"}</span></div>
    <div class="bar"><div class="fill" style="width:${percent.toFixed(1)}%"></div></div>
    <div class="steps">${steps}</div>
    <p class="muted">${pr.stage >= 2 ? `<strong>${pr.issues_found}</strong> issues found so far. ` : ""}Expected total: about ${duration(estimate)}.
      ${thoughtsStep() ? "Meanwhile, write down your own thoughts on the reviews below." : ""}</p></div>`;
}

// Drawn once (redrawing would lose what the author is typing); only the status line updates.
function renderNotes() {
  $("#notesBox").innerHTML = `<div class="card">
    <h3>Your thoughts on the reviews</h3>
    <p class="muted">Before you see the issues: which concerns matter most to you? Which do you
    disagree with or find minor? The AI takes your thoughts into account in every issue chat.</p>
    <textarea id="notes" rows="8" placeholder="E.g. The sample concern of R2 is the key one. I disagree with R1 on the theory - we already discuss it in section 2..."></textarea>
    <div class="row" style="justify-content:space-between;align-items:center">
      <span class="muted" id="notesStatus"></span>
      <button class="btn primary" id="notesNext" disabled>Next →</button></div></div>`;
  $("#notes").oninput = () => { $("#notesNext").disabled = !$("#notes").value.trim(); };
  $("#notesNext").onclick = saveNotes;
}

function renderNotesStatus() {
  const box = $("#notesStatus");
  if (!box) return;
  const p = state.project;
  box.textContent = p.status === "ready"
    ? `✓ The issues are ready (${p.issues.length}). Write your thoughts, then press Next.`
    : p.status === "error" ? "" : "Write your thoughts, then press Next (the issues follow when the agent is done).";
}

async function saveNotes() {
  const btn = $("#notesNext");
  btn.disabled = true;
  try {
    state.project = await api(`/api/projects/${encodeURIComponent(state.project.id)}/notes`,
      { method: "PUT", body: JSON.stringify({ notes: $("#notes").value }) });
    renderProject();
  } catch (err) {
    btn.disabled = false;
    toast(`Could not save: ${err.message}`);
  }
}

// "Tackle first": in the order they were ticked. Section tabs: open issues first, then by
// severity (highest first), then by ID.
function issuesIn(tab) {
  const issues = state.project.issues;
  if (tab === FOCUS) {
    return issues.filter((i) => i.focused_at).sort((a, b) => a.focused_at.localeCompare(b.focused_at));
  }
  return issues.filter((i) => i.section === tab)
    .sort((a, b) => a.resolved - b.resolved || b.severity - a.severity || a.id - b.id);
}

function reportBadges(issue) {
  return [...new Set(issue.sources.map((s) => s.report))].map((r) => {
    const role = issue.sources.find((s) => s.report === r).role;
    return `<span class="badge ${role === "Reviewer" ? "" : "editor"}">${esc(r)}</span>`;
  }).join("");
}

function renderProject() {
  const p = state.project;
  renderProgress();
  const tabs = [FOCUS, OVERARCHING, ...p.sections];
  // Step 1: only the progress and the thoughts. Then the issues, once the agent has found some.
  const step1 = thoughtsStep();
  $("#notesBox").classList.toggle("hidden", !step1);
  renderNotesStatus();
  $("#tabs").classList.toggle("hidden", step1 || !p.issues.length);
  $(".board").classList.toggle("hidden", step1 || !p.issues.length);
  $("#tabs").innerHTML = tabs.map((t) =>
    `<button class="tab ${t === state.tab ? "active" : ""} ${t === FOCUS ? "focus" : ""}" data-tab="${esc(t)}">${t === FOCUS ? "★ " : ""}${esc(t)} (${issuesIn(t).length})</button>`).join("");

  const list = issuesIn(state.tab);
  const empty = state.tab === FOCUS
    ? "Tick “Tackle first” on the issues you want to work on first; they collect here."
    : "No issues in this part.";
  $("#issueList").innerHTML = list.length ? list.map((i) => `
    <div class="issue ${i.id === state.issueId ? "active" : ""} ${i.resolved ? "resolved" : ""}" data-issue="${i.id}">
      <div class="issuehead"><span class="iid">Issue ${i.id}</span>
        <label class="tick" title="Show it in the Tackle first tab"><input type="checkbox" data-focus="${i.id}" ${i.focused_at ? "checked" : ""} /> Tackle first</label></div>
      <div class="t">${esc(i.title)}</div>
      <div class="meta">${reportBadges(i)}
        ${state.tab === FOCUS ? `<span class="badge">${esc(i.section)}</span>` : ""}
        <span class="badge" title="Severity, 1 (minor) to 5 (could sink the paper)">severity ${i.severity}/5</span>
        ${i.resolved ? '<span class="badge less">✓ resolved</span>' : i.chat_started ? '<span class="badge warn">chat started</span>' : ""}
      </div></div>`).join("")
    : `<div class="empty">${empty}</div>`;
  renderIssueInfo();
}

$("#main").addEventListener("click", (e) => {
  const focus = e.target.closest("[data-focus]");
  if (focus) return setIssue(Number(focus.dataset.focus), { focus: focus.checked });
  if (e.target.closest(".tick")) return; // the label around the checkbox
  const resolve = e.target.closest("[data-resolve]");
  if (resolve) return setIssue(Number(resolve.dataset.resolve), { resolved: resolve.dataset.to === "1" });
  const go = e.target.closest("[data-goto]");
  if (go) return state.sending ? undefined : goToIssue(Number(go.dataset.goto));
  const tab = e.target.closest("[data-tab]");
  const issue = e.target.closest("[data-issue]");
  if (tab) { state.tab = tab.dataset.tab; renderProject(); }
  if (issue && !state.sending) openIssue(Number(issue.dataset.issue));
});

async function setIssue(id, change) {
  try {
    const updated = await api(`/api/projects/${encodeURIComponent(state.project.id)}/issues/${id}`,
      { method: "PATCH", body: JSON.stringify(change) });
    state.project.issues = state.project.issues.map((i) => (i.id === id ? updated : i));
  } catch (err) {
    toast(`Could not update the issue: ${err.message}`);
  }
  renderProject();
}

// --- Issue panel and chat ------------------------------------------------------------------
function currentIssue() {
  return state.project?.issues.find((i) => i.id === state.issueId) || null;
}

function modelOptions(selected) {
  return state.models.models.map((m) =>
    `<option value="${esc(m.id)}" ${m.id === selected ? "selected" : ""}>${esc(m.label)}</option>`).join("");
}

function renderIssueInfo() {
  const i = currentIssue();
  const panel = $("#panel");
  if (!i) {
    panel.innerHTML = '<div class="empty">Choose an issue to work on it.</div>';
    return;
  }
  if (!$("#issueInfo")) {
    panel.innerHTML = `<div class="issueinfo" id="issueInfo"></div>
      <div class="chat"><div class="messages" id="messages"></div>
        <form class="composer" id="composer">
          <textarea id="message" rows="3" placeholder="Your view... (Enter to send, Shift+Enter for a new line)"></textarea>
          <div class="send"><select id="chatModel" title="Model for this chat">${modelOptions(state.chatModel || state.project.model)}</select>
            <button class="btn primary" type="submit" id="sendBtn">Send</button></div></form></div>`;
    $("#composer").onsubmit = (e) => { e.preventDefault(); send(); };
    $("#message").onkeydown = (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
    };
    $("#chatModel").onchange = (e) => { state.chatModel = e.target.value; };
  }
  const unverified = '<span class="badge warn" title="The highlighted words were not found word for word in this paragraph - check it">not verbatim?</span>';
  $("#issueInfo").innerHTML = `
    <div class="issuehead"><span class="iid">Issue ${i.id}</span>
      <span class="actions">
        <label class="tick"><input type="checkbox" data-focus="${i.id}" ${i.focused_at ? "checked" : ""} /> Tackle first</label>
        <button class="btn small ${i.resolved ? "" : "primary"}" data-resolve="${i.id}" data-to="${i.resolved ? 0 : 1}">${i.resolved ? "Reopen" : "✓ Resolve"}</button>
      </span></div>
    <h2 class="${i.resolved ? "done" : ""}">${esc(i.title)}</h2>
    <div class="meta" style="display:flex;gap:6px;flex-wrap:wrap;font-size:11px">
      <span class="badge">${esc(i.section)}</span><span class="badge">severity ${i.severity}/5</span>
      ${i.resolved ? '<span class="badge less">✓ resolved</span>' : ""}</div>
    <h4>Summary</h4><p class="summary">${esc(i.summary)}</p>
    <h4>What the reviews say</h4>
    ${i.sources.map((s) => `<div class="quote ${s.role === "Reviewer" ? "" : "editor"}">
      <div class="who"><span class="badge ${s.role === "Reviewer" ? "" : "editor"}">${esc(s.report)}</span>
        ${s.paragraph ? `<span class="muted">paragraph ${s.paragraph}</span>` : ""}${s.verified ? "" : unverified}</div>
      ${highlighted(s.passage, s.highlight)}${alsoIn(s)}</div>`).join("")}`;
}

// A paragraph that feeds several issues: link to the others, so one answer can cover them all.
function alsoIn(source) {
  if (!source.also_in?.length) return "";
  const links = source.also_in.map((id) => {
    const other = state.project.issues.find((i) => i.id === id);
    return `<button class="link" data-goto="${id}" title="${esc(other?.title || "")}">Issue ${id}</button>`;
  }).join(", ");
  return `<div class="alsoin">↔ This paragraph is also in ${links}</div>`;
}

// Open another issue: in its own tab, unless it is in the "Tackle first" tab we are on.
function goToIssue(id) {
  const issue = state.project.issues.find((i) => i.id === id);
  if (!issue) return;
  if (!(state.tab === FOCUS && issue.focused_at)) state.tab = issue.section;
  openIssue(id);
  document.querySelector(`.issue[data-issue="${id}"]`)?.scrollIntoView({ block: "nearest" });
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
      { message, model: $("#chatModel").value }, (ev) => {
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
  if (!state.models.models.some((m) => m.id === state.model)) state.model = state.models.default;
  const saved = localStorage.getItem("rnr.project");
  if (saved) await openProject(saved);
  else showUpload();
}

start();
