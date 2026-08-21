const SUGGESTIONS = [
  "calculate 24 / 6",
  "remember that project is KRYPTON",
  "what is my project",
  "what time is it",
  "plan a launch checklist",
  "search for FastAPI",
];

const state = {
  sessionId: localStorage.getItem("krypton.sessionId") || null,
  sending: false,
  view: localStorage.getItem("krypton.view") || "command",
  filePath: "main.py",
};

const logEl = document.getElementById("log");
const sessionsEl = document.getElementById("sessions");
const factsEl = document.getElementById("facts");
const promptEl = document.getElementById("prompt");
const sendEl = document.getElementById("send");
const composerEl = document.getElementById("composer");
const healthEl = document.getElementById("health-dot");
const modeEl = document.getElementById("mode-label");
const toolsEl = document.getElementById("tool-names");
const titleEl = document.getElementById("session-title");
const railEl = document.getElementById("rail");
const backdropEl = document.getElementById("backdrop");
const menuBtn = document.getElementById("menu-toggle");
const activityEl = document.getElementById("activity");
const toolStatusEl = document.getElementById("tool-status");
const clockEl = document.getElementById("clock");

const VIEW_TITLES = {
  command: "Command Center",
  chat: "Conversation",
  code: "Coding Workspace",
  signal: "Signal Space",
  pulse: "Pulse / Research",
  memory: "Long-term Memory",
  plans: "Plans & Tasks",
  systems: "Systems Control",
  settings: "Configuration",
};

function setRailOpen(open) {
  railEl.classList.toggle("open", open);
  document.body.classList.toggle("rail-open", open);
  backdropEl.hidden = !open;
  menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
  menuBtn.setAttribute("aria-label", open ? "Close sessions" : "Open sessions");
}
function closeRail() { setRailOpen(false); }
function openRail() { setRailOpen(true); }

function errorMessage(data, fallback) {
  const detail = data && data.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((item) => item.msg || JSON.stringify(item)).join("; ");
  return fallback;
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(errorMessage(data, response.statusText || "Request failed"));
  return data;
}

function setView(name) {
  state.view = name;
  localStorage.setItem("krypton.view", name);
  document.querySelectorAll(".view").forEach((view) => {
    view.classList.toggle("active", view.dataset.view === name);
  });
  document.querySelectorAll(".nav-btn, .dock button").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === name);
  });
  if (!state.sessionId) titleEl.textContent = VIEW_TITLES[name] || name;
  closeRail();
  if (name === "command") renderCommand();
  if (name === "code") renderCode();
  if (name === "pulse") renderPulse();
  if (name === "plans") renderPlans();
  if (name === "systems") renderSystems();
  if (name === "settings") renderSettings();
  if (name === "signal") {
    requestAnimationFrame(() => {
      if (window.KryptonSignal) {
        window.KryptonSignal.resize();
        window.KryptonSignal.reload();
      }
    });
  }
}

function renderEmpty() {
  logEl.innerHTML = `
    <div class="empty">
      <h3>Agent channel open</h3>
      <p>KRYPTON can calculate, remember, plan, search, and inspect the workspace.</p>
      <div class="suggestions">
        ${SUGGESTIONS.map((item) => `<button type="button" class="suggestion">${item}</button>`).join("")}
      </div>
    </div>`;
  logEl.querySelectorAll(".suggestion").forEach((button) => {
    button.onclick = () => {
      setView("chat");
      sendMessage(button.textContent);
    };
  });
}

function addMessage(role, content, toolCalls, extraClass) {
  const empty = logEl.querySelector(".empty");
  if (empty) empty.remove();
  const div = document.createElement("article");
  div.className = `msg ${role}${extraClass ? ` ${extraClass}` : ""}`;
  const who = document.createElement("div");
  who.className = "who";
  who.textContent = role === "user" ? "You" : "KRYPTON";
  const body = document.createElement("div");
  body.textContent = content;
  div.append(who, body);
  if (toolCalls && toolCalls.length) {
    const meta = document.createElement("div");
    meta.className = "meta";
    toolCalls.forEach((tool) => {
      const pill = document.createElement("span");
      pill.className = "tool-pill" + (tool && tool.ok === false ? " bad" : "");
      pill.textContent = (tool && tool.name) || tool;
      meta.appendChild(pill);
    });
    div.appendChild(meta);
  }
  logEl.appendChild(div);
  logEl.scrollTop = logEl.scrollHeight;
  return div;
}

function setSending(sending) {
  state.sending = sending;
  sendEl.disabled = sending;
  promptEl.disabled = sending;
  sendEl.textContent = sending ? "…" : "Send";
  composerEl.setAttribute("aria-busy", sending ? "true" : "false");
}

async function loadHealth() {
  try {
    const health = await api("/health");
    healthEl.textContent = health.llm_configured ? "online · llm" : "online · local";
    healthEl.className = "dot ok";
    modeEl.textContent = health.llm_configured ? "llm os" : "local-first os";
    toolsEl.innerHTML = "";
    toolStatusEl.innerHTML = "";
    for (const name of health.tools) {
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.textContent = name;
      toolsEl.appendChild(chip);
      const row = document.createElement("div");
      row.className = "activity-item";
      row.innerHTML = `<b>${name}</b> ready`;
      toolStatusEl.appendChild(row);
    }
  } catch (_error) {
    healthEl.textContent = "offline";
    healthEl.className = "dot bad";
  }
}

async function loadSessions() {
  try {
    const data = await api("/api/sessions");
    sessionsEl.innerHTML = "";
    if (!data.sessions.length) {
      sessionsEl.innerHTML = '<div class="fact">No conversations yet.</div>';
      return;
    }
    for (const session of data.sessions) {
      const item = document.createElement("div");
      item.className = "session-item" + (session.id === state.sessionId ? " active" : "");
      item.setAttribute("role", "listitem");
      const label = document.createElement("span");
      label.textContent = session.title;
      const remove = document.createElement("button");
      remove.className = "danger tiny";
      remove.type = "button";
      remove.textContent = "✕";
      remove.onclick = async (event) => {
        event.stopPropagation();
        try {
          await api(`/api/sessions/${session.id}`, { method: "DELETE" });
          if (state.sessionId === session.id) {
            state.sessionId = null;
            localStorage.removeItem("krypton.sessionId");
            titleEl.textContent = VIEW_TITLES[state.view];
            renderEmpty();
          }
          await loadSessions();
        } catch (error) {
          addMessage("assistant", `Error: ${error.message}`, [], "error");
        }
      };
      item.onclick = () => {
        setView("chat");
        selectSession(session.id);
      };
      item.append(label, remove);
      sessionsEl.appendChild(item);
    }
  } catch (error) {
    sessionsEl.innerHTML = `<div class="fact">Could not load sessions: ${error.message}</div>`;
  }
}

async function loadMemory() {
  try {
    const data = await api("/api/memory");
    factsEl.innerHTML = "";
    if (!data.facts.length) {
      factsEl.innerHTML = '<div class="fact">No stored facts yet.</div>';
      return;
    }
    for (const fact of data.facts) {
      const item = document.createElement("div");
      item.className = "fact";
      const text = document.createElement("span");
      const key = document.createElement("strong");
      key.textContent = fact.key;
      text.append(key, document.createTextNode(`: ${fact.value}`));
      const remove = document.createElement("button");
      remove.className = "danger tiny";
      remove.type = "button";
      remove.textContent = "✕";
      remove.onclick = async () => {
        try {
          await api(`/api/memory/${encodeURIComponent(fact.key)}`, { method: "DELETE" });
          await loadMemory();
        } catch (error) {
          addMessage("assistant", `Error: ${error.message}`, [], "error");
        }
      };
      item.append(text, remove);
      factsEl.appendChild(item);
    }
  } catch (error) {
    factsEl.innerHTML = `<div class="fact">Could not load memory: ${error.message}</div>`;
  }
}

function paintMessages(messages) {
  logEl.innerHTML = "";
  if (!messages.length) {
    renderEmpty();
    return;
  }
  for (const message of messages) addMessage(message.role, message.content, (message.meta && message.meta.tool_calls) || []);
}

async function selectSession(sessionId) {
  state.sessionId = sessionId;
  localStorage.setItem("krypton.sessionId", sessionId);
  const data = await api(`/api/sessions/${sessionId}/messages`);
  titleEl.textContent = data.session.title;
  paintMessages(data.messages);
  await loadSessions();
  closeRail();
}

async function restoreSession() {
  if (!state.sessionId) {
    titleEl.textContent = VIEW_TITLES[state.view];
    renderEmpty();
    return;
  }
  try {
    await selectSession(state.sessionId);
  } catch (_error) {
    state.sessionId = null;
    localStorage.removeItem("krypton.sessionId");
    titleEl.textContent = VIEW_TITLES[state.view];
    renderEmpty();
  }
}

async function startNewSession() {
  state.sessionId = null;
  localStorage.removeItem("krypton.sessionId");
  titleEl.textContent = VIEW_TITLES.chat;
  setView("chat");
  renderEmpty();
  await loadSessions();
  closeRail();
  promptEl.focus();
}

async function sendMessage(raw) {
  const message = (raw || "").trim();
  if (!message || state.sending) return;
  setView("chat");
  setSending(true);
  promptEl.value = "";
  const userBubble = addMessage("user", message);
  const pending = addMessage("assistant", "Thinking…", [], "pending");
  try {
    const data = await api("/api/chat", {
      method: "POST",
      body: JSON.stringify({ message, session_id: state.sessionId }),
    });
    state.sessionId = data.session.id;
    localStorage.setItem("krypton.sessionId", state.sessionId);
    pending.remove();
    addMessage("assistant", data.reply, data.tool_calls || []);
    titleEl.textContent = data.session.title;
    await loadSessions();
    await loadMemory();
    await loadActivity();
    if (window.KryptonSignal) window.KryptonSignal.reload();
  } catch (error) {
    userBubble.remove();
    pending.remove();
    promptEl.value = message;
    addMessage("assistant", `Error: ${error.message}`, [], "error");
  } finally {
    setSending(false);
    promptEl.focus();
  }
}

async function loadActivity() {
  try {
    const data = await api("/api/activity");
    activityEl.innerHTML = "";
    if (!data.activity.length) {
      activityEl.innerHTML = '<div class="activity-item">No agent activity yet.</div>';
      return;
    }
    data.activity.slice(0, 12).forEach((item) => {
      const row = document.createElement("div");
      row.className = "activity-item";
      row.innerHTML = `<b>${item.kind}</b> ${item.title}`;
      activityEl.appendChild(row);
    });
  } catch (error) {
    activityEl.textContent = error.message;
  }
}

async function renderCommand() {
  const root = document.getElementById("view-command");
  try {
    const status = await api("/api/status");
    const counts = status.counts;
    root.innerHTML = `
      <div class="panel-head"><h2>Command center</h2><span class="muted">${status.mode} · ${status.model}</span></div>
      <div class="module-grid">
        <article class="card" data-go="chat"><h3>Chat</h3><div class="stat">${counts.sessions}</div><p class="muted">sessions</p></article>
        <article class="card" data-go="memory"><h3>Memory</h3><div class="stat">${counts.facts}</div><p class="muted">facts</p></article>
        <article class="card" data-go="plans"><h3>Plans</h3><div class="stat">${counts.open_tasks}</div><p class="muted">open tasks</p></article>
        <article class="card" data-go="code"><h3>Workspace</h3><div class="stat">${counts.files}</div><p class="muted">files</p></article>
        <article class="card" data-go="systems"><h3>Tools</h3><div class="stat">${counts.tools}</div><p class="muted">ready</p></article>
        <article class="card" data-go="signal"><h3>Signal</h3><p class="muted">interactive 3D graph of live state</p></article>
      </div>
      <p class="muted">KRYPTON is a local-first personal OS. Use Chat for the agent, Code for files/terminal, Pulse for live research.</p>`;
    root.querySelectorAll("[data-go]").forEach((card) => {
      card.onclick = () => setView(card.dataset.go);
    });
  } catch (error) {
    root.textContent = error.message;
  }
}

async function renderCode() {
  const root = document.getElementById("view-code");
  const listing = await api("/api/workspace/files");
  const files = listing.files.filter((item) => item.kind === "file");
  if (!files.find((item) => item.path === state.filePath) && files[0]) state.filePath = files[0].path;
  let content = "";
  try {
    content = (await api(`/api/workspace/file?path=${encodeURIComponent(state.filePath)}`)).content;
  } catch (error) {
    content = `// ${error.message}`;
  }
  root.innerHTML = `
    <div class="panel-head"><h2>Coding workspace</h2><span class="muted">${listing.root}</span></div>
    <div class="code-layout">
      <div class="file-list">${files.map((file) => `<div class="file-item${file.path === state.filePath ? " active" : ""}" data-path="${file.path}">${file.path}</div>`).join("")}</div>
      <div>
        <textarea id="editor" class="editor">${escapeHtml(content)}</textarea>
        <form class="code-form" id="save-form">
          <input id="save-path" value="${escapeHtml(state.filePath)}" />
          <button type="submit">Save file</button>
        </form>
        <form class="term-form" id="term-form">
          <input id="term-cmd" placeholder="ls, pwd, python3 main.py, git status" />
          <button type="submit">Run</button>
        </form>
        <pre id="term-out" class="term">workspace ready</pre>
      </div>
    </div>`;
  root.querySelectorAll(".file-item").forEach((item) => {
    item.onclick = () => {
      state.filePath = item.dataset.path;
      renderCode();
    };
  });
  document.getElementById("save-form").onsubmit = async (event) => {
    event.preventDefault();
    const path = document.getElementById("save-path").value.trim();
    const body = document.getElementById("editor").value;
    await api("/api/workspace/file", { method: "PUT", body: JSON.stringify({ path, content: body }) });
    state.filePath = path;
    await renderCode();
    await loadActivity();
  };
  document.getElementById("term-form").onsubmit = async (event) => {
    event.preventDefault();
    const command = document.getElementById("term-cmd").value.trim();
    const out = document.getElementById("term-out");
    if (!command) return;
    try {
      const result = await api("/api/workspace/terminal", { method: "POST", body: JSON.stringify({ command }) });
      out.textContent = `$ ${result.command}\n${result.stdout || ""}${result.stderr || ""}\nexit ${result.code}`;
    } catch (error) {
      out.textContent = `error: ${error.message}`;
    }
    await loadActivity();
  };
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

async function renderPulse(query = "artificial intelligence") {
  const root = document.getElementById("view-pulse");
  root.innerHTML = `<div class="panel-head"><h2>Pulse</h2></div><p class="muted">Loading live sources…</p>`;
  try {
    const data = await api(`/api/news?q=${encodeURIComponent(query)}`);
    root.innerHTML = `
      <div class="panel-head"><h2>Pulse / research</h2><span class="muted">${data.status}</span></div>
      <form id="pulse-form" class="split-form">
        <input id="pulse-q" value="${escapeHtml(query)}" />
        <button type="submit">Search sources</button>
      </form>
      <div class="news-list">
        ${(data.items || []).map((item) => `<article class="news-item"><a href="${item.url}" target="_blank" rel="noreferrer">${escapeHtml(item.title)}</a><div class="muted">${escapeHtml(item.source)} — ${escapeHtml(item.snippet || "")}</div></article>`).join("") || '<p class="muted">No live results. Try another query.</p>'}
      </div>`;
    document.getElementById("pulse-form").onsubmit = (event) => {
      event.preventDefault();
      renderPulse(document.getElementById("pulse-q").value.trim());
    };
  } catch (error) {
    root.innerHTML = `<p class="muted">Research feed failed: ${escapeHtml(error.message)}</p>`;
  }
}

async function renderPlans() {
  const root = document.getElementById("view-plans");
  const data = await api("/api/tasks");
  root.innerHTML = `
    <div class="panel-head"><h2>Plans</h2></div>
    <form id="task-form" class="split-form">
      <input id="task-title" placeholder="New task" />
      <button type="submit">Add</button>
    </form>
    <div class="task-list">
      ${data.tasks.map((task) => `<div class="task"><strong>${escapeHtml(task.title)}</strong><div class="muted">${escapeHtml(task.status)}</div><button class="tiny" data-id="${task.id}" data-status="${task.status === "open" ? "done" : "open"}">${task.status === "open" ? "Complete" : "Reopen"}</button></div>`).join("") || '<p class="muted">No tasks yet. Ask chat to plan a goal.</p>'}
    </div>`;
  document.getElementById("task-form").onsubmit = async (event) => {
    event.preventDefault();
    const title = document.getElementById("task-title").value.trim();
    if (!title) return;
    await api("/api/tasks", { method: "POST", body: JSON.stringify({ title }) });
    renderPlans();
  };
  root.querySelectorAll("button[data-id]").forEach((btn) => {
    btn.onclick = async () => {
      await api(`/api/tasks/${btn.dataset.id}`, { method: "PATCH", body: JSON.stringify({ status: btn.dataset.status }) });
      renderPlans();
    };
  });
}

async function renderSystems() {
  const root = document.getElementById("view-systems");
  const [status, tools] = await Promise.all([api("/api/status"), api("/api/tools")]);
  root.innerHTML = `
    <div class="panel-head"><h2>Systems</h2><span class="muted">${status.version}</span></div>
    <p class="muted">Tool layer is shared by the local reasoner and any OpenAI-compatible model.</p>
    <div class="task-list">
      ${tools.tools.map((tool) => `<div class="card"><h3>${tool.name}</h3><p class="muted">${escapeHtml(tool.description)}</p></div>`).join("")}
    </div>`;
}

async function renderSettings() {
  const root = document.getElementById("view-settings");
  const data = await api("/api/settings");
  root.innerHTML = `
    <div class="panel-head"><h2>Settings</h2><span class="muted">${data.provider}</span></div>
    <form id="settings-form" class="settings-form">
      <label class="muted">Model<input name="llm_model" value="${escapeHtml(data.llm_model)}" /></label>
      <label class="muted">OpenAI-compatible base URL<input name="llm_base_url" value="${escapeHtml(data.llm_base_url)}" /></label>
      <label class="muted">API key ${data.llm_api_key_set ? `(${escapeHtml(data.llm_api_key_preview)})` : "(not set)"}<input name="llm_api_key" type="password" placeholder="leave blank to keep" /></label>
      <label class="muted"><input name="search_enabled" type="checkbox" ${data.search_enabled ? "checked" : ""} /> Enable web search</label>
      <button type="submit">Save configuration</button>
    </form>
    <p class="muted">No credits or usage caps are imposed by KRYPTON. Keys stay on this machine.</p>`;
  document.getElementById("settings-form").onsubmit = async (event) => {
    event.preventDefault();
    const form = event.target;
    const payload = {
      llm_model: form.llm_model.value,
      llm_base_url: form.llm_base_url.value,
      search_enabled: form.search_enabled.checked,
    };
    if (form.llm_api_key.value.trim()) payload.llm_api_key = form.llm_api_key.value.trim();
    await api("/api/settings", { method: "PUT", body: JSON.stringify(payload) });
    await loadHealth();
    renderSettings();
  };
}

document.getElementById("new-session").onclick = startNewSession;
document.getElementById("refresh-memory").onclick = loadMemory;
document.getElementById("close-rail").onclick = closeRail;
menuBtn.onclick = () => setRailOpen(!railEl.classList.contains("open"));
backdropEl.onclick = closeRail;
document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeRail(); }, true);
document.querySelectorAll(".nav-btn, .dock button").forEach((btn) => {
  btn.onclick = () => setView(btn.dataset.view);
});
document.getElementById("omni").onsubmit = async (event) => {
  event.preventDefault();
  const value = document.getElementById("omni-input").value;
  document.getElementById("omni-input").value = "";
  await sendMessage(value);
};
document.getElementById("memory-form").onsubmit = async (event) => {
  event.preventDefault();
  const key = document.getElementById("memory-key").value.trim();
  const value = document.getElementById("memory-value").value.trim();
  if (!key || !value) return;
  await api("/api/memory", { method: "POST", body: JSON.stringify({ key, value }) });
  document.getElementById("memory-key").value = "";
  document.getElementById("memory-value").value = "";
  await loadMemory();
};
composerEl.onsubmit = async (event) => {
  event.preventDefault();
  await sendMessage(promptEl.value);
};
promptEl.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    composerEl.requestSubmit();
  }
});
setInterval(() => {
  clockEl.textContent = new Date().toISOString().replace("T", " ").slice(0, 19) + "Z";
}, 1000);

async function boot() {
  await loadHealth();
  await restoreSession();
  await loadSessions();
  await loadMemory();
  await loadActivity();
  setView(state.view);
}

boot();
setInterval(loadHealth, 20000);
