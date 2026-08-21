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

function setRailOpen(open) {
  railEl.classList.toggle("open", open);
  document.body.classList.toggle("rail-open", open);
  backdropEl.hidden = !open;
  menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
  menuBtn.setAttribute("aria-label", open ? "Close sessions" : "Open sessions");
}

function closeRail() {
  setRailOpen(false);
}

function openRail() {
  setRailOpen(true);
}

function errorMessage(data, fallback) {
  const detail = data && data.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((item) => item.msg || JSON.stringify(item)).join("; ");
  }
  return fallback;
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(errorMessage(data, response.statusText || "Request failed"));
  }
  return data;
}

function renderEmpty() {
  logEl.innerHTML = `
    <div class="empty">
      <h3>Ready when you are</h3>
      <p>KRYPTON can calculate, remember facts, plan work, check the time, and search the web.</p>
      <div class="suggestions">
        ${SUGGESTIONS.map((item) => `<button type="button" class="suggestion">${item}</button>`).join("")}
      </div>
    </div>
  `;
  logEl.querySelectorAll(".suggestion").forEach((button) => {
    button.onclick = () => sendMessage(button.textContent);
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
    modeEl.textContent = health.llm_configured ? "llm agent" : "local-first agent";
    toolsEl.innerHTML = "";
    for (const name of health.tools) {
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.textContent = name;
      toolsEl.appendChild(chip);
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
      remove.setAttribute("aria-label", `Delete ${session.title}`);
      remove.textContent = "✕";
      remove.onclick = async (event) => {
        event.stopPropagation();
        try {
          await api(`/api/sessions/${session.id}`, { method: "DELETE" });
          if (state.sessionId === session.id) {
            state.sessionId = null;
            localStorage.removeItem("krypton.sessionId");
            titleEl.textContent = "New session";
            renderEmpty();
          }
          await loadSessions();
        } catch (error) {
          addMessage("assistant", `Error: ${error.message}`, [], "error");
        }
      };
      item.onclick = () => selectSession(session.id);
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
      remove.setAttribute("aria-label", `Forget ${fact.key}`);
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
  for (const message of messages) {
    const tools = (message.meta && message.meta.tool_calls) || [];
    addMessage(message.role, message.content, tools);
  }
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
    titleEl.textContent = "New session";
    renderEmpty();
    return;
  }
  try {
    await selectSession(state.sessionId);
  } catch (_error) {
    state.sessionId = null;
    localStorage.removeItem("krypton.sessionId");
    titleEl.textContent = "New session";
    renderEmpty();
  }
}

async function startNewSession() {
  state.sessionId = null;
  localStorage.removeItem("krypton.sessionId");
  titleEl.textContent = "New session";
  renderEmpty();
  await loadSessions();
  closeRail();
  promptEl.focus();
}

async function sendMessage(raw) {
  const message = (raw || "").trim();
  if (!message || state.sending) return;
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

document.getElementById("new-session").onclick = startNewSession;
document.getElementById("refresh-memory").onclick = loadMemory;
document.getElementById("close-rail").onclick = closeRail;
menuBtn.onclick = () => setRailOpen(!railEl.classList.contains("open"));
backdropEl.onclick = closeRail;

document.addEventListener(
  "keydown",
  (event) => {
    if (event.key === "Escape") closeRail();
  },
  true,
);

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

async function boot() {
  await loadHealth();
  await restoreSession();
  await loadSessions();
  await loadMemory();
}

boot();
setInterval(loadHealth, 20000);
