const state = {
  sessionId: localStorage.getItem("krypton.sessionId") || null,
};

const logEl = document.getElementById("log");
const sessionsEl = document.getElementById("sessions");
const factsEl = document.getElementById("facts");
const promptEl = document.getElementById("prompt");
const healthEl = document.getElementById("health-dot");
const modeEl = document.getElementById("mode-label");
const toolsEl = document.getElementById("tool-names");
const titleEl = document.getElementById("session-title");

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || response.statusText || "Request failed");
  }
  return data;
}

function addMessage(role, content, meta) {
  const div = document.createElement("div");
  div.className = `msg ${role}`;
  div.textContent = content;
  if (meta) {
    const info = document.createElement("div");
    info.className = "meta";
    info.textContent = meta;
    div.appendChild(info);
  }
  logEl.appendChild(div);
  logEl.scrollTop = logEl.scrollHeight;
}

async function loadHealth() {
  try {
    const health = await api("/health");
    healthEl.textContent = "online";
    healthEl.className = "dot ok";
    modeEl.textContent = health.llm_configured ? "llm agent" : "local-first agent";
    toolsEl.innerHTML = "";
    for (const name of health.tools) {
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.textContent = name;
      toolsEl.appendChild(chip);
    }
  } catch (error) {
    healthEl.textContent = "offline";
    healthEl.className = "dot bad";
  }
}

async function loadSessions() {
  const data = await api("/api/sessions");
  sessionsEl.innerHTML = "";
  for (const session of data.sessions) {
    const item = document.createElement("div");
    item.className = "session-item" + (session.id === state.sessionId ? " active" : "");
    item.textContent = session.title;
    item.onclick = () => selectSession(session.id);
    sessionsEl.appendChild(item);
  }
}

async function loadMemory() {
  const data = await api("/api/memory");
  factsEl.innerHTML = "";
  if (!data.facts.length) {
    factsEl.innerHTML = '<div class="fact">No stored facts yet.</div>';
    return;
  }
  for (const fact of data.facts) {
    const item = document.createElement("div");
    item.className = "fact";
    item.textContent = `${fact.key}: ${fact.value}`;
    factsEl.appendChild(item);
  }
}

async function selectSession(sessionId) {
  state.sessionId = sessionId;
  localStorage.setItem("krypton.sessionId", sessionId);
  const data = await api(`/api/sessions/${sessionId}/messages`);
  titleEl.textContent = data.session.title;
  logEl.innerHTML = "";
  for (const message of data.messages) {
    const tools = (message.meta && message.meta.tool_calls) || [];
    const meta = tools.length ? `tools: ${tools.map((t) => t.name).join(", ")}` : "";
    addMessage(message.role, message.content, meta);
  }
  await loadSessions();
}

async function ensureSession() {
  if (state.sessionId) {
    try {
      await selectSession(state.sessionId);
      return;
    } catch (_error) {
      state.sessionId = null;
    }
  }
  const data = await api("/api/sessions", {
    method: "POST",
    body: JSON.stringify({ title: "New session" }),
  });
  await selectSession(data.session.id);
}

document.getElementById("new-session").onclick = async () => {
  const data = await api("/api/sessions", {
    method: "POST",
    body: JSON.stringify({ title: "New session" }),
  });
  await selectSession(data.session.id);
};

document.getElementById("refresh-memory").onclick = loadMemory;

document.getElementById("composer").onsubmit = async (event) => {
  event.preventDefault();
  const message = promptEl.value.trim();
  if (!message) return;
  promptEl.value = "";
  addMessage("user", message);
  try {
    const data = await api("/api/chat", {
      method: "POST",
      body: JSON.stringify({ message, session_id: state.sessionId }),
    });
    state.sessionId = data.session.id;
    localStorage.setItem("krypton.sessionId", state.sessionId);
    const tools = data.tool_calls || [];
    const meta = [data.mode, tools.length ? `tools: ${tools.map((t) => t.name).join(", ")}` : ""]
      .filter(Boolean)
      .join(" · ");
    addMessage("assistant", data.reply, meta);
    titleEl.textContent = data.session.title;
    await loadSessions();
    await loadMemory();
  } catch (error) {
    addMessage("assistant", `Error: ${error.message}`, "error");
  }
};

promptEl.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    document.getElementById("composer").requestSubmit();
  }
});

loadHealth();
ensureSession();
loadMemory();
