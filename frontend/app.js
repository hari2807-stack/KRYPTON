const state = {
  sessionId: localStorage.getItem("krypton.sessionId") || null,
  sending: false,
  view: localStorage.getItem("krypton.view") || "chat",
  filePath: "main.py",
  tabs: ["main.py"],
  dirty: {},
  buffers: {},
  revealTools: localStorage.getItem("krypton.developer") === "true",
  reduceMotion: false,
  voiceOutput: localStorage.getItem("krypton.voiceOutput") !== "false",
  listening: false,
  speaking: false,
  voiceMode: false,
  voiceTarget: null,
  silenceRetries: 0,
  listenTimer: null,
  avatarState: "idle",
  lastHeard: "",
  lastHeardAt: 0,
  nativeVoice: false,
  voicePaused: false,
  abort: null,
  attachments: [],
  developer: localStorage.getItem("krypton.developer") === "true",
  voiceRate: Number(localStorage.getItem("krypton.voiceRate") || "0.96"),
  voiceVolume: Number(localStorage.getItem("krypton.voiceVolume") || "1"),
  maleVoice: localStorage.getItem("krypton.maleVoice") !== "false",
  autoSpeak: localStorage.getItem("krypton.voiceOutput") !== "false",
  gestures: false,
};

const els = {
  log: document.getElementById("log"),
  sessions: document.getElementById("sessions"),
  facts: document.getElementById("facts"),
  prompt: document.getElementById("prompt"),
  send: document.getElementById("send"),
  composer: document.getElementById("composer"),
  health: document.getElementById("health-dot"),
  mode: document.getElementById("mode-label"),
  tools: document.getElementById("tool-names"),
  title: document.getElementById("session-title"),
  rail: document.getElementById("rail"),
  backdrop: document.getElementById("backdrop"),
  menu: document.getElementById("menu-toggle"),
  activity: document.getElementById("activity"),
  toolStatus: document.getElementById("tool-status"),
  clock: document.getElementById("clock"),
  context: document.getElementById("chat-context"),
  runHistory: document.getElementById("run-history"),
  eventDetail: document.getElementById("event-detail"),
  operatorPanel: document.getElementById("operator-panel"),
  operatorPresence: document.getElementById("operator-presence"),
  approvalQueue: document.getElementById("approval-queue"),
  memoryLayers: document.getElementById("memory-layers"),
  jobList: document.getElementById("job-list"),
  verificationPanel: document.getElementById("verification-panel"),
  contextDigest: document.getElementById("context-digest"),
  avatar: document.getElementById("jarvis-avatar"),
  avatarState: document.getElementById("jarvis-avatar-state"),
  voiceInputBtn: document.getElementById("voice-input-btn"),
  voiceOutputBtn: document.getElementById("voice-output-btn"),
  chatVoiceBtn: document.getElementById("chat-voice-btn"),
};

/* Phase 17 Voice & Avatar Subsystems */
const VoiceProvider = {
  recognition: null,
  synthesis: window.speechSynthesis || null,
  currentUtterance: null,

  initSTT(onResult, onEnd, onError) {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition || null;
    if (!SpeechRecognition) {
      return null;
    }
    const rec = new SpeechRecognition();
    rec.continuous = false;
    rec.interimResults = false;
    rec.lang = "en-US";
    rec.onresult = (event) => {
      const text = event.results[0][0].transcript;
      if (onResult) onResult(text);
    };
    rec.onend = () => {
      if (onEnd) onEnd();
    };
    rec.onerror = (err) => {
      if (onError) onError(err);
    };
    this.recognition = rec;
    return rec;
  },

  startListening(onResult, onEnd, onError) {
    if (!this.recognition) {
      this.initSTT(onResult, onEnd, onError);
    }
    if (!this.recognition) {
      throw new Error("Speech-to-text API not supported on this browser.");
    }
    try {
      this.recognition.start();
    } catch (e) {
      // already started or busy
    }
  },

  stopListening() {
    if (this.recognition) {
      try {
        this.recognition.stop();
      } catch (e) {}
    }
  },

  speak(text, onStart, onEnd, onError) {
    if (!this.synthesis || !text) {
      if (onEnd) onEnd();
      return;
    }
    this.stopSpeaking();
    const clean = jarvisSpeakText(text);
    if (!clean) {
      if (onEnd) onEnd();
      return;
    }

    const utterance = new SpeechSynthesisUtterance(clean);
    utterance.rate = state.voiceRate || 0.96;
    utterance.pitch = state.maleVoice === false ? 1.0 : 0.85;
    utterance.volume = Math.max(0.2, Math.min(1, Number(state.voiceVolume) || 1));
    const voices = this.synthesis.getVoices ? this.synthesis.getVoices() : [];
    const male = state.maleVoice === false
      ? null
      : voices.find((v) => /male|david|daniel|george|fred|alex|rishi|hindi male/i.test(`${v.name} ${v.voiceURI}`))
      || voices.find((v) => /en-US|en_GB|hi-IN/i.test(v.lang) && !/female|zira|samantha|karen|moira/i.test(v.name));
    if (male) utterance.voice = male;
    utterance.onstart = () => {
      state.speaking = true;
      setAvatarState("speaking");
      if (onStart) onStart();
    };
    utterance.onend = () => {
      state.speaking = false;
      if (onEnd) onEnd();
    };
    utterance.onerror = () => {
      state.speaking = false;
      if (onError) onError();
      else if (onEnd) onEnd();
    };
    this.currentUtterance = utterance;
    try {
      this.synthesis.speak(utterance);
    } catch (_error) {
      state.speaking = false;
      if (onError) onError();
      else if (onEnd) onEnd();
    }
  },

  stopSpeaking() {
    if (this.synthesis) {
      this.synthesis.cancel();
      state.speaking = false;
      if (state.avatarState === "speaking") {
        setAvatarState(state.sending ? "working" : "idle");
      }
    }
  },
};

const NativeVoice = {
  get bridge() {
    return window.KryptonAndroidVoice || null;
  },
  available() {
    try {
      return !!(this.bridge && typeof this.bridge.available === "function" && this.bridge.available());
    } catch (_err) {
      return false;
    }
  },
  startListening() {
    if (this.bridge && this.bridge.startListening) this.bridge.startListening();
  },
  stopListening() {
    if (this.bridge && this.bridge.stopListening) this.bridge.stopListening();
  },
  speak(text) {
    if (this.bridge && this.bridge.speak) this.bridge.speak(text || "");
  },
  stopSpeaking() {
    if (this.bridge && this.bridge.stopSpeaking) this.bridge.stopSpeaking();
  },
  setVoiceMode(on) {
    if (this.bridge && this.bridge.setVoiceMode) this.bridge.setVoiceMode(!!on);
  },
  pause() {
    if (this.bridge && this.bridge.pause) this.bridge.pause();
  },
};

function nativeVoiceActive() {
  return state.nativeVoice || NativeVoice.available();
}

window.KryptonNativeVoice = {
  onTranscript(text) {
    handleHeardTranscript(text, "android-native");
  },
  onState(label) {
    const name = String(label || "").toUpperCase();
    if (name === "LISTENING") {
      state.listening = true;
      state.speaking = false;
      setVoiceChrome();
      setAvatarState("listening");
    } else if (name === "SPEAKING") {
      state.speaking = true;
      state.listening = false;
      setVoiceChrome();
      setAvatarState("speaking");
    } else if (name === "PROCESSING") {
      state.listening = false;
      setVoiceChrome();
      setAvatarState("thinking");
    } else if (name === "PAUSED") {
      state.listening = false;
      state.speaking = false;
      setVoiceChrome();
      setAvatarState("idle");
    } else if (name === "IDLE") {
      state.listening = false;
      if (!state.speaking && !state.sending) setAvatarState(state.voiceMode ? "idle" : "idle");
      setVoiceChrome();
    }
  },
  onError(payload) {
    const err = payload && typeof payload === "object" ? payload : { error: String(payload || ""), message: "" };
    const name = err.error || "";
    if (name === "not-allowed" || name === "service-not-allowed") {
      stopVoiceMode(err.message || "Microphone permission was denied. Voice mode is off. I am still available by text.");
      return;
    }
    if (name === "aborted" || name === "busy") return;
    if (state.voiceMode && !state.sending && !state.speaking) {
      state.silenceRetries += 1;
      scheduleListen(name === "no-speech" ? 500 : 900);
    }
  },
  onSpeakDone() {
    onVoiceTurnComplete();
  },
  onPermission(granted) {
    if (!granted) {
      stopVoiceMode("Microphone permission denied. Use the text composer.");
    }
  },
  onEngine() {
    state.nativeVoice = NativeVoice.available();
  },
};

function handleHeardTranscript(text, source) {
  const spoken = String(text || "").trim();
  state.listening = false;
  state.silenceRetries = 0;
  setVoiceChrome();
  if (!spoken) {
    scheduleListen(400);
    return;
  }
  const now = Date.now();
  if (spoken.toLowerCase() === state.lastHeard && now - state.lastHeardAt < 1600) {
    scheduleListen(400);
    return;
  }
  state.lastHeard = spoken.toLowerCase();
  state.lastHeardAt = now;
  if (/^(stop listening|stop|that's all|thats all)[.!?]?$/i.test(spoken)) {
    stopVoiceMode();
    addMessage("assistant", "Voice mode off. I am still here if you type.", [], "info");
    return;
  }
  if (/^(pause|be quiet|quiet)[.!?]?$/i.test(spoken)) {
    state.voicePaused = true;
    if (nativeVoiceActive()) NativeVoice.pause();
    else VoiceProvider.stopListening();
    state.listening = false;
    setVoiceChrome();
    setAvatarState("idle");
    addMessage("assistant", "Voice paused. Tap the mic to resume, or type.", [], "info");
    return;
  }
  if (state.speaking) {
    if (nativeVoiceActive()) NativeVoice.stopSpeaking();
    else VoiceProvider.stopSpeaking();
  }
  const target = state.voiceTarget || document.getElementById("omni-input") || els.prompt;
  setAvatarState("thinking");
  if (target) target.value = spoken;
  sendMessage(spoken, source || "voice");
}

function jarvisSpeakText(reply) {
  const text = String(reply || "")
    .replace(/```[\s\S]*?```/g, " code block omitted ")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/https?:\/\/\S+/g, "")
    .replace(/[-*•#]/g, " ")
    .trim();
  const cut = text.search(/\n(?:UNDERSTOOD:|PLAN:|ACTION:|RESULT:|NEXT:|POLICY:)/);
  let spoken = (cut >= 0 ? text.slice(0, cut) : text.split("\n")[0] || text).replace(/\s+/g, " ").trim();
  if (spoken.length > 420) spoken = spoken.slice(0, 420).replace(/\s+\S*$/, "");
  return spoken;
}

function speakAssistantReply(reply) {
  if (!state.voiceOutput && !state.voiceMode) {
    setAvatarState(state.voiceMode ? "listening" : "idle");
    return;
  }
  if (nativeVoiceActive()) {
    state.nativeVoice = true;
    state.speaking = true;
    setAvatarState("speaking");
    NativeVoice.speak(jarvisSpeakText(reply));
    return;
  }
  VoiceProvider.speak(
    reply,
    null,
    () => onVoiceTurnComplete(),
    () => onVoiceTurnComplete()
  );
}

function onVoiceTurnComplete() {
  state.speaking = false;
  if (state.voiceMode && !state.sending && !state.voicePaused) {
    scheduleListen(280);
  } else if (!state.listening) {
    setAvatarState("idle");
  }
}

function setVoiceChrome() {
  const on = state.voiceMode || state.listening;
  if (els.voiceInputBtn) {
    els.voiceInputBtn.classList.toggle("recording", on);
    els.voiceInputBtn.classList.toggle("voice-mode", state.voiceMode);
    els.voiceInputBtn.title = state.voiceMode
      ? "Voice mode on — tap to stop listening"
      : "Start voice mode (does not record until you tap)";
  }
  if (els.chatVoiceBtn) {
    els.chatVoiceBtn.classList.toggle("recording", on);
    els.chatVoiceBtn.classList.toggle("voice-mode", state.voiceMode);
  }
}

function stopVoiceMode(message) {
  state.voiceMode = false;
  state.voicePaused = false;
  state.listening = false;
  state.silenceRetries = 0;
  if (state.listenTimer) {
    clearTimeout(state.listenTimer);
    state.listenTimer = null;
  }
  if (nativeVoiceActive()) {
    NativeVoice.setVoiceMode(false);
    NativeVoice.stopListening();
    NativeVoice.stopSpeaking();
  }
  VoiceProvider.stopListening();
  VoiceProvider.stopSpeaking();
  setVoiceChrome();
  setAvatarState("idle");
  if (message) addMessage("assistant", message, [], "error");
}

function scheduleListen(delayMs) {
  if (!state.voiceMode || state.sending || state.voicePaused) return;
  if (state.listenTimer) clearTimeout(state.listenTimer);
  state.listenTimer = setTimeout(() => startVoiceListen(), delayMs || 0);
}

function startVoiceListen() {
  if (!state.voiceMode || state.sending || state.speaking || state.voicePaused) return;
  if (nativeVoiceActive()) {
    state.nativeVoice = true;
    state.listening = true;
    setVoiceChrome();
    setAvatarState("listening");
    NativeVoice.startListening();
    return;
  }
  try {
    state.listening = true;
    setVoiceChrome();
    setAvatarState("listening");
    VoiceProvider.startListening(
      (text) => handleHeardTranscript(text, "voice"),
      () => {
        state.listening = false;
        setVoiceChrome();
        if (state.voiceMode && !state.sending && !state.speaking) {
          state.silenceRetries += 1;
          scheduleListen(state.silenceRetries > 3 ? 1600 : 450);
        } else if (!state.speaking) {
          setAvatarState("idle");
        }
      },
      (err) => {
        state.listening = false;
        setVoiceChrome();
        const name = (err && err.error) || "";
        if (name === "not-allowed" || name === "service-not-allowed") {
          stopVoiceMode("Microphone permission was denied. Voice mode is off. I am still available by text.");
          return;
        }
        if (name === "aborted") {
          if (state.voiceMode && !state.sending && !state.speaking) scheduleListen(300);
          return;
        }
        if (state.voiceMode && !state.sending) {
          state.silenceRetries += 1;
          scheduleListen(name === "no-speech" ? 500 : 900);
        } else {
          setAvatarState("idle");
        }
      }
    );
  } catch (err) {
    state.listening = false;
    setVoiceChrome();
    stopVoiceMode(`Voice input is unavailable: ${err.message || err}`);
  }
}

function setAvatarState(st) {
  state.avatarState = st;
  if (els.avatar) els.avatar.className = `avatar avatar-${st}`;
  if (els.avatarState) {
    const labels = { idle: "ready", listening: "listening", thinking: "thinking", working: "executing", speaking: "speaking", error: "error" };
    els.avatarState.textContent = labels[st] || st;
  }
  const pill = document.getElementById("ai-state");
  if (pill) {
    const map = { idle: "READY", listening: "LISTENING", thinking: "THINKING", working: "EXECUTING", speaking: "SPEAKING", error: "ERROR" };
    const label = map[st] || "READY";
    pill.textContent = label;
    pill.className = "ai-state " + (st === "idle" ? "ready" : st === "working" ? "executing" : st);
  }
  const live = document.getElementById("status-live");
  if (live) {
    live.textContent = st === "error" ? "ERROR" : "ACTIVE";
    live.className = st === "error" ? "" : "ok";
  }
}

const TITLES = {
  command: "KRyPTON",
  chat: "KRyPTON",
  workspace: "Files",
  code: "Coding",
  signal: "3D Studio",
  pulse: "Research",
  memory: "Memory",
  plans: "Plans",
  systems: "Systems",
  settings: "Settings",
  developer: "Developer",
};

function setRailOpen(open) {
  els.rail.classList.toggle("open", open);
  document.body.classList.toggle("rail-open", open);
  els.backdrop.hidden = !open;
  els.menu.setAttribute("aria-expanded", open ? "true" : "false");
}
const closeRail = () => setRailOpen(false);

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

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function plainText(value) {
  return String(value || "")
    .replace(/<[^>]+>/g, " ")
    .replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/&#x2F;/gi, "/")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/\s+/g, " ")
    .trim();
}

function setView(name, fromHash) {
  if (!TITLES[name]) name = "chat";
  if (name === "command" || name === "plans" || name === "systems") name = name === "systems" ? "developer" : "chat";
  state.view = name;
  localStorage.setItem("krypton.view", name);
  if (!fromHash) {
    const next = "#" + name;
    if (location.hash !== next) history.replaceState(null, "", next);
  }
  document.querySelectorAll(".view").forEach((view) => view.classList.toggle("active", view.dataset.view === name));
  document.querySelectorAll(".nav-btn, .dock button[data-view]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === name);
  });
  if (!state.sessionId) els.title.textContent = TITLES[name] || name;
  closeRail();
  const loaders = {
    command: renderCommand,
    workspace: renderWorkspace,
    code: renderCode,
    pulse: renderPulse,
    plans: renderPlans,
    systems: renderSystems,
    developer: renderDeveloper,
    settings: renderSettings,
    memory: loadMemory,
  };
  if (loaders[name]) loaders[name]();
  if (name === "signal" && window.KryptonSignal) {
    requestAnimationFrame(() => {
      window.KryptonSignal.resize();
      window.KryptonSignal.reload();
      refreshScene(false);
    });
  }
}

function renderEmpty() {
  els.log.innerHTML = `
    <div class="empty">
      <h3>Hello, I'm KRyPTON.</h3>
      <p>Talk naturally. Attach a file. Ask me to search, remember, code, or create a hologram.</p>
      <div id="chat-suggestions" class="suggestions"></div>
    </div>`;
  loadSuggestionButtons(document.getElementById("chat-suggestions"));
}

function addMessage(role, content, toolCalls, extraClass) {
  const empty = els.log.querySelector(".empty");
  if (empty) empty.remove();
  const div = document.createElement("article");
  div.className = `msg ${role}${extraClass ? ` ${extraClass}` : ""}`;
  const who = document.createElement("div");
  who.className = "who";
  who.textContent = role === "user" ? "YOU" : role === "tool" ? "Tool" : "KRyPTON";
  const body = document.createElement("div");
  body.className = "body";
  body.textContent = content;
  div.append(who, body);
  if (toolCalls && toolCalls.length) {
    const meta = document.createElement("div");
    meta.className = "meta";
    toolCalls.forEach((tool) => {
      const pill = document.createElement("span");
      pill.className = "tool-pill" + (tool && tool.ok === false ? " bad" : "");
      pill.textContent = `${(tool && tool.name) || tool}${tool && tool.ok === false ? " failed" : tool && tool.ok ? " done" : ""}`;
      meta.appendChild(pill);
    });
    div.appendChild(meta);
    if (state.revealTools) {
      const details = document.createElement("details");
      details.className = "tool-details";
      details.innerHTML = `<summary>Tool payload</summary><pre>${escapeHtml(JSON.stringify(toolCalls, null, 2))}</pre>`;
      div.appendChild(details);
    }
  }
  els.log.appendChild(div);
  els.log.scrollTop = els.log.scrollHeight;
  return { wrap: div, body };
}

function addExecution(execution) {
  if (!execution) return;
  const live = createLiveTimeline();
  hydrateTimelineFromExecution(live, execution);
}

function hydrateTimelineFromExecution(live, execution) {
  if (!live || !execution) return;
  live.setExecution(execution);
  if (execution.intent) live.upsert({ key: "intent", label: "Understanding request", state: "done" });
  if ((execution.plan || []).length) {
    const names = execution.plan.map((step) => step.name || step).join(" → ");
    live.upsert({ key: "plan", label: "Creating execution plan", state: "done", detail: names });
  }
  (execution.steps || []).forEach((step, index) => {
    if (!step.name) return;
    const failed = step.ok === false || step.status === "failed" || step.status === "rejected";
    live.upsert({
      key: `tool-${step.name}-${index}`,
      label: toolLabel(step.name),
      state: failed ? "failed" : "done",
      detail: step.result && step.result.error ? String(step.result.error) : "",
      duration: step.duration_ms,
    });
  });
  if (execution.status === "awaiting_approval") {
    live.upsert({ key: "approval", label: "Waiting for approval", state: "wait" });
    live.showApproval(execution);
  } else if (execution.status === "complete") {
    live.upsert({ key: "verify", label: "Verifying result", state: "done" });
    live.upsert({ key: "done", label: "Execution complete", state: "done" });
  }
}

function toolLabel(name) {
  const labels = {
    calculate: "Calculating",
    current_time: "Checking time",
    remember: "Writing memory",
    recall: "Reading memory",
    forget: "Forgetting fact",
    list_memory: "Listing memory",
    plan_tasks: "Planning tasks",
    web_search: "Searching the web",
    list_workspace: "Searching workspace",
    read_file: "Reading file",
    write_file: "Writing file",
    delete_file: "Deleting file",
    display_3d_object: "Creating hologram",
    edit_3d_scene: "Editing 3D scene",
    search_3d_asset: "Searching 3D assets",
    import_3d_asset: "Importing 3D asset",
    run_scene_code: "Running scene code",
    device_control: "Device control",
    open_settings: "Opening settings",
    open_app: "Opening app",
    open_url: "Opening URL",
    device_status: "Reading device",
  };
  return labels[name] || `Running ${name}`;
}

function isSceneTool(name) {
  return ["display_3d_object", "edit_3d_scene", "search_3d_asset", "import_3d_asset", "run_scene_code"].includes(name);
}

function applyWorkspaceScene(scene) {
  if (!window.KryptonSignal || !scene) return;
  if (typeof window.KryptonSignal.applyScene === "function") {
    window.KryptonSignal.applyScene(scene);
  } else if (scene.selected && window.KryptonSignal.set3DObject) {
    window.KryptonSignal.set3DObject(scene.selected.name, scene.selected.category || "model", (scene.selected.scale || [1])[0], scene.selected.color);
  }
}

async function refreshScene(switchView) {
  try {
    const scene = await api("/api/scene");
    applyWorkspaceScene(scene);
    const inspector = document.getElementById("scene-inspector-body");
    if (inspector) {
      const selected = scene.selected;
      if (!selected) {
        inspector.innerHTML = '<p class="muted">No holographic object yet. Say “create a hologram of a train.”</p>';
      } else {
        const parts = selected.parts ? Object.keys(selected.parts).join(", ") : "—";
        const light = scene.lighting || {};
        const engine = selected.parts && selected.parts.engine;
        const engineScale = engine && engine.scale != null ? Number(engine.scale).toFixed(2) : "";
        inspector.innerHTML = `<div><b>${escapeHtml(selected.name)}</b> · ${escapeHtml(selected.kind || "model")}</div>
          <div class="muted">source ${escapeHtml(selected.source || "procedural")} · material ${escapeHtml(selected.material || "hologram")}</div>
          <div class="muted">scale ${escapeHtml((selected.scale || []).map((n) => Number(n).toFixed(2)).join(" × ") || "1")}${engineScale ? ` · engine ${escapeHtml(engineScale)}` : ""} · glow ${escapeHtml(String(selected.glow ?? 0))}</div>
          <div class="muted">rot ${escapeHtml((selected.rotation || []).map((n) => `${Number(n).toFixed(0)}°`).join(" ") || "0°")}</div>
          <div class="muted">parts ${escapeHtml(parts)}</div>
          <div class="muted">${(selected.animations || []).length ? "anim " + escapeHtml((selected.animations || []).map((a) => a.name).join(", ")) : "no animation"} · view ${escapeHtml((scene.camera && scene.camera.view) || "orbit")}</div>
          <div class="muted">light key ${escapeHtml(String(light.key ?? 0.82))} · ambient ${escapeHtml(String(light.ambient ?? 0.28))}</div>`;
      }
    }
    if (switchView && state.view !== "signal") setView("signal");
    else if (window.KryptonSignal && window.KryptonSignal.resize) window.KryptonSignal.resize();
  } catch (_error) {
    /* scene API is optional on older views */
  }
}

function bindScenePicker() {
  if (!window.KryptonSignal) return;
  window.KryptonSignal.onPickObject = async (id) => {
    try {
      await api("/api/scene/select", { method: "POST", body: JSON.stringify({ target: id }) });
      await refreshScene(false);
    } catch (_error) {
      /* selection is best-effort while the scene is still loading */
    }
  };
}

function createLiveTimeline() {
  const empty = els.log.querySelector(".empty");
  if (empty) empty.remove();
  const div = document.createElement("article");
  div.className = "msg execution live-timeline";
  div.innerHTML = `<div class="who-row"><div class="who">KRYPTON</div><div class="run-controls"></div></div><ol class="timeline"></ol><pre class="model-out" hidden></pre><div class="approval-slot"></div>`;
  els.log.appendChild(div);
  const list = div.querySelector(".timeline");
  const slot = div.querySelector(".approval-slot");
  const controls = div.querySelector(".run-controls");
  const modelOut = div.querySelector(".model-out");
  const items = new Map();
  let execution = null;
  let failedStep = null;
  let running = true;
  const recorded = [];

  function render() {
    list.innerHTML = "";
    items.forEach((item) => {
      const li = document.createElement("li");
      li.className = item.state || "active";
      if (item.selected) li.classList.add("selected");
      const mark = item.state === "done" ? "✓" : item.state === "failed" ? "✕" : item.state === "wait" ? "○" : "●";
      const dur = item.duration ? `${item.duration}ms` : "";
      li.innerHTML = `<span class="mark">${mark}</span><span>${escapeHtml(item.label)}${item.detail ? `<div class="detail">${escapeHtml(item.detail)}</div>` : ""}</span><span class="dur">${escapeHtml(dur)}</span>`;
      li.onclick = () => {
        items.forEach((other) => { other.selected = false; });
        item.selected = true;
        inspectEvent(item.event || { type: item.label, ...item });
        render();
      };
      list.appendChild(li);
    });
    els.log.scrollTop = els.log.scrollHeight;
  }

  function showStop() {
    controls.innerHTML = "";
    if (!running || live.replay || !execution || !execution.id) return;
    const stop = document.createElement("button");
    stop.type = "button";
    stop.className = "tiny ghost";
    stop.textContent = "Stop";
    stop.onclick = () => cancelExecution(execution.id, live);
    controls.appendChild(stop);
  }

  function showRetry() {
    if (live.replay || !failedStep || !execution || !execution.id) return;
    let row = slot.querySelector(".retry-row");
    if (!row) {
      row = document.createElement("div");
      row.className = "retry-row";
      slot.appendChild(row);
    }
    row.innerHTML = `<span class="muted">Retry failed ${escapeHtml(failedStep.tool || "step")}?</span>`;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "tiny";
    btn.textContent = "Retry";
    btn.onclick = () => retryExecution(execution.id, failedStep, live);
    row.appendChild(btn);
  }

  const live = {
    wrap: div,
    setExecution(next) {
      execution = next;
    },
    upsert(item) {
      if (!item.event && recorded.length) item.event = recorded[recorded.length - 1];
      items.set(item.key, { ...items.get(item.key), ...item });
      render();
      if (els.toolStatus) {
        els.toolStatus.textContent = `${item.label}${item.detail ? ` · ${item.detail}` : ""}`;
      }
    },
    showApproval(current) {
      execution = current || execution;
      if (live.replay || !execution || !execution.id) return;
      const path = (execution.pending && execution.pending.arguments && execution.pending.arguments.path) || "workspace";
      const name = (execution.pending && execution.pending.name) || "change";
      slot.innerHTML = "";
      const row = document.createElement("div");
      row.className = "approval-row";
      row.innerHTML = `<span class="muted">APPROVE or REJECT ${escapeHtml(name)} on ${escapeHtml(path)}</span>`;
      const yes = document.createElement("button");
      yes.type = "button";
      yes.className = "tiny";
      yes.textContent = "APPROVE";
      yes.onclick = () => resolveExecution(execution.id, true, live);
      const no = document.createElement("button");
      no.type = "button";
      no.className = "tiny ghost";
      no.textContent = "REJECT";
      no.onclick = () => resolveExecution(execution.id, false, live);
      row.append(yes, no);
      slot.appendChild(row);
      showStop();
    },
    applyEvent(event) {
      const type = event.type;
      if (type && type !== "result" && type !== "stream_end") recorded.push(event);
      if (event.execution_id && execution && !execution.id) execution.id = event.execution_id;
      if (type === "execution_started") {
        execution = execution || {};
        execution.id = event.execution_id || execution.id;
        running = !live.replay;
        live.upsert({ key: "start", label: "Live execution", state: "active", event });
        showStop();
      }
      if (type === "context_built") {
        live.upsert({ key: "context", label: "Context assembled", state: "done", detail: "bounded session/memory/workspace", event });
      }
      if (type === "intent_detected") {
        setAvatarState("thinking");
        renderOperatorPanel({ intent: event.intent, goal: event.goal });
        live.upsert({ key: "intent", label: "Intent", state: "done", detail: event.intent || event.goal || "", event });
      }
      if (type === "plan_created") {
        setAvatarState("thinking");
        renderOperatorPanel({ plan: event.plan || [], goal: event.goal });
      }
      if (type === "risk_assessed") {
        renderOperatorPanel({
          risk_level: event.risk_level,
          approval: event.approval_required ? "required" : "none",
        });
        live.upsert({ key: "risk", label: `Risk ${event.risk_level || ""}`, state: event.approval_required ? "wait" : "done", event });
      }
      if (type === "tool_selected") {
        renderOperatorPanel({ tool: event.tool, risk_level: event.risk_level || renderOperatorPanel.current?.risk_level });
      }
      if (type === "operator_state_changed") {
        renderOperatorPanel({ operator_state: event.operator_state });
        if (els.operatorPresence) els.operatorPresence.textContent = event.operator_state || "IDLE";
        live.upsert({ key: "operator", label: event.operator_state || "operator", state: "active", event });
      }
      if (type === "operator_summary") {
        renderOperatorPanel({
          operator_state: event.operator_state,
          intent: event.intent,
          goal: event.goal,
          risk_level: event.risk_level,
        });
        live.upsert({ key: "operator", label: event.operator_state || "COMPLETED", state: event.operator_state === "FAILED" ? "failed" : "done", event });
      }
      if (type === "thinking" || type === "processing") {
        live.upsert({ key: "think", label: event.message || "Understanding request", state: "active", event });
      }
      if (type === "token" && event.text) {
        modelOut.hidden = false;
        modelOut.textContent = (modelOut.textContent + event.text).slice(-800);
      }
      if (type === "planning") {
        live.upsert({ key: "think", label: "Understanding request", state: "done", event });
        const names = (event.plan || []).map((step) => step.name || step).join(" → ");
        live.upsert({ key: "plan", label: "Creating execution plan", state: "done", detail: names || event.intent || "", event });
      }
      if (type === "tool_started" || type === "tool_progress") {
        setAvatarState("working");
        live.upsert({
          key: `tool-${event.tool}`,
          label: toolLabel(event.tool),
          state: "active",
          detail: event.message || event.tool,
          event,
        });
      }
      if (type === "tool_completed") {
        if (isSceneTool(event.tool) && event.ok) {
          refreshScene(true);
        }
        live.upsert({
          key: `tool-${event.tool}`,
          label: toolLabel(event.tool),
          state: event.ok === false || event.status === "failed" ? "failed" : "done",
          detail: event.summary || event.reason || "",
          duration: event.duration_ms,
          event,
        });
        if (event.ok === false || event.status === "failed") {
          failedStep = { tool: event.tool };
          setAvatarState("error");
        }
      }
      if (type === "observation") {
        live.upsert({
          key: `obs-${event.tool || items.size}`,
          label: "Observed result",
          state: event.ok === false ? "failed" : "done",
          detail: event.summary || event.message || "",
          event,
        });
      }
      if (type === "retry") {
        live.upsert({ key: `retry-${event.tool || items.size}`, label: `Retrying ${event.tool || "step"}`, state: "active", detail: `attempt ${event.attempt || 1}`, event });
        failedStep = null;
        running = true;
        showStop();
      }
      if (type === "approval_required") {
        live.upsert({ key: "approval", label: "Waiting for approval", state: "wait", detail: event.tool || "", event });
        if (!execution) execution = { id: event.execution_id, pending: { name: event.tool, arguments: event.arguments || {} }, status: "awaiting_approval" };
        else {
          execution.status = "awaiting_approval";
          execution.pending = { name: event.tool, arguments: event.arguments || {} };
        }
        live.showApproval(execution);
      }
      if (type === "verification") live.upsert({ key: "verify", label: "Verifying result", state: "active" });
      if (type === "policy_violation") {
        live.upsert({
          key: `policy-violation-${items.size}`,
          label: `Policy violation (${event.violation_type || "restricted"})`,
          state: "failed",
          detail: event.reason || event.tool || "action blocked by policy",
          event,
        });
      }
      if (type === "budget_exceeded") {
        live.upsert({
          key: "budget",
          label: `Budget limit (${event.budget || "limit"})`,
          state: "wait",
          detail: event.capability ? `${event.capability} skipped` : `max ${event.limit}`,
          event,
        });
      }
      if (type === "cancellation_requested") {
        running = false;
        live.upsert({ key: "cancel", label: "Cancellation requested", state: "wait", event });
        controls.innerHTML = "";
      }
      if (type === "cancelled") {
        running = false;
        live.upsert({ key: "cancel", label: "Cancelled", state: "failed", event });
        live.upsert({ key: "start", label: "Live execution", state: "failed" });
        controls.innerHTML = "";
        slot.innerHTML = "";
      }
      if (type === "error") {
        setAvatarState("error");
        live.upsert({
          key: event.tool ? `tool-${event.tool}` : `err-${items.size}`,
          label: event.tool ? `${toolLabel(event.tool)} failed` : "Execution error",
          state: "failed",
          detail: event.reason || event.message || "error",
          event,
        });
        if (event.tool) failedStep = { tool: event.tool };
      }
      if (type === "execution_completed") {
        running = false;
        live.upsert({ key: "think", state: items.get("think") ? "done" : undefined, label: items.get("think")?.label || "Understanding request" });
        live.upsert({ key: "verify", label: "Verifying result", state: "done" });
        live.upsert({ key: "done", label: "Execution complete", state: "done", event });
        live.upsert({ key: "start", label: "Live execution", state: "done" });
        controls.innerHTML = "";
        if (failedStep) {
          showRetry();
          setAvatarState("error");
        } else {
          slot.innerHTML = "";
          if (!state.speaking) setAvatarState("idle");
        }
      }
      if (type === "final_response" && event.text) {
        live.upsert({ key: "reply", label: event.status === "cancelled" ? "Cancelled" : "Final response", state: event.status === "cancelled" ? "failed" : "done", event });
      }
      if (type === "result" && event.execution) {
        execution = event.execution;
        if (event.execution.status === "awaiting_approval") live.showApproval(event.execution);
        if (event.execution.status === "cancelled" || event.execution.run_state === "cancelled") {
          live.applyEvent({ type: "cancelled" });
        }
        if (failedStep && event.execution.status === "complete") showRetry();
      }
    },
  };
  live.upsert({ key: "start", label: "Live execution", state: "active" });
  live.recorded = recorded;
  return live;
}

function formatRunTime(value) {
  if (!value) return "";
  const text = String(value);
  if (text.includes("T")) return text.replace("T", " ").slice(11, 16);
  return text.slice(11, 16) || text.slice(0, 16);
}

function inspectEvent(event) {
  if (!els.eventDetail || !event) return;
  const rows = [
    ["TYPE", event.type || ""],
    ["SEQ", event.seq != null ? String(event.seq) : ""],
    ["TIME", event.ts ? new Date(event.ts * 1000).toISOString().replace("T", " ").slice(0, 19) : ""],
    ["RUN", event.run_state || ""],
    ["OPERATOR", event.operator_state || ""],
    ["RISK", event.risk_level || ""],
    ["EXEC", event.execution_id || ""],
    ["TOOL", event.tool || ""],
    ["DURATION", event.duration_ms != null ? `${event.duration_ms}ms` : ""],
    ["INPUT", event.arguments ? JSON.stringify(event.arguments) : (event.message || "")],
    ["OUTPUT", event.summary || event.text || event.reply || ""],
    ["ERROR", event.reason || event.error || ""],
  ].filter((row) => row[1]);
  els.eventDetail.classList.remove("muted");
  els.eventDetail.innerHTML = `<div class="kv">${rows.map(([key, value]) => `<span>${escapeHtml(key)}</span><span>${escapeHtml(String(value).slice(0, 500))}</span>`).join("")}</div>`;
}

function renderOperatorPanel(patch = {}) {
  if (!els.operatorPanel) return;
  const current = renderOperatorPanel.current || {
    operator_state: "IDLE",
    intent: "",
    goal: "",
    plan: [],
    tool: "",
    risk_level: "",
    approval: "",
    subgoals: [],
    capabilities: [],
    policy: null,
  };
  Object.assign(current, patch);
  renderOperatorPanel.current = current;
  const plan = (current.plan || []).map((step) => step.name || step).filter(Boolean).join(" → ");
  const subgoals = current.subgoals || [];
  const policyMode = (current.policy && current.policy.approval_mode) || "";
  const deniedTools = (current.policy && current.policy.permissions && current.policy.permissions.denied_tools) || [];
  const protectedPaths = (current.policy && current.policy.permissions && current.policy.permissions.protected_paths) || [];
  const durationBudget = (current.policy && current.policy.budget && current.policy.budget.max_duration_seconds) || null;
  const rateBudget = (current.policy && current.policy.budget && current.policy.budget.max_tool_calls_per_minute) || null;
  const policyTags = [
    policyMode,
    deniedTools.length ? `denied:${deniedTools.join(",")}` : "",
    protectedPaths.length ? `protected:${protectedPaths.join(",")}` : "",
    durationBudget ? `timeout:${durationBudget}s` : "",
    rateBudget ? `rate:${rateBudget}/min` : "",
  ].filter(Boolean).join(" · ");
  els.operatorPanel.classList.remove("muted");
  els.operatorPanel.innerHTML = `
    <div class="operator-state">${escapeHtml(current.operator_state || "IDLE")}</div>
    <div class="kv">
      <span>INTENT</span><span>${escapeHtml(current.intent || "—")}</span>
      <span>GOAL</span><span>${escapeHtml((current.goal || "").slice(0, 160) || "—")}</span>
      <span>PLAN</span><span>${escapeHtml(plan || "—")}</span>
      <span>TOOL</span><span>${escapeHtml(current.tool || "—")}</span>
      <span>RISK</span><span>${escapeHtml(current.risk_level || "—")}</span>
      <span>APPROVAL</span><span>${escapeHtml(current.approval || "none")}</span>
      <span>POLICY</span><span>${escapeHtml(policyTags || policyMode || "server_gates")}</span>
      <span>TOOLS</span><span>${escapeHtml((current.capabilities || []).slice(0, 8).join(" · ") || "—")}</span>
    </div>
    ${subgoals.length ? `<div class="subgoal-list">${subgoals.map((sg) => `<div class="subgoal-row"><b>${escapeHtml(sg.status || "pending")}</b> ${escapeHtml(sg.title || sg.capability || sg.id || "")} · ${escapeHtml(sg.risk || "")}</div>`).join("")}</div>` : ""}`;
}

async function loadRunHistory() {
  if (!els.runHistory) return;
  try {
    const data = await api("/api/executions?limit=12");
    const runs = data.executions || [];
    if (!runs.length) {
      els.runHistory.innerHTML = '<div class="muted">No runs yet.</div>';
      return;
    }
    els.runHistory.innerHTML = runs.map((run) => {
      const label = run.run_state || run.status || "";
      const seq = run.run_seq != null ? `#${run.run_seq}` : String(run.id || "").slice(0, 8);
      return `<div class="run-item" data-run="${escapeHtml(run.id)}"><b>${escapeHtml(seq)}</b><span>${escapeHtml(label)}</span><span>${escapeHtml(formatRunTime(run.updated_at))}</span></div>`;
    }).join("");
    els.runHistory.querySelectorAll("[data-run]").forEach((row) => {
      row.onclick = () => openRunReplay(row.dataset.run);
    });
  } catch (error) {
    els.runHistory.textContent = error.message;
  }
}

async function openRunReplay(executionId) {
  setView("chat");
  document.querySelector(".os").classList.add("show-inspector");
  const data = await api(`/api/executions/${executionId}/events`);
  const live = createLiveTimeline();
  live.replay = true;
  const who = live.wrap.querySelector(".who");
  if (who) who.textContent = "KRYPTON · replay";
  live.setExecution({ id: executionId });
  (data.events || []).forEach((event) => live.applyEvent(event));
  const first = (data.events || []).find((event) => event.type && event.type !== "result");
  if (first) inspectEvent(first);
  if (els.runHistory) {
    els.runHistory.querySelectorAll("[data-run]").forEach((row) => {
      row.classList.toggle("active", row.dataset.run === executionId);
    });
  }
  addMessage("assistant", "Replay is read-only. Tools were not executed again.", []);
}

async function cancelExecution(executionId, live) {
  try {
    const data = await api(`/api/executions/${executionId}/cancel`, { method: "POST" });
    if (live) {
      live.applyEvent({ type: "cancellation_requested", execution_id: executionId });
      if (data.execution && (data.execution.status === "cancelled" || data.execution.run_state === "cancelled")) {
        live.applyEvent({ type: "cancelled", execution_id: executionId });
        live.setExecution(data.execution);
      }
    }
  } catch (error) {
    addMessage("assistant", `Error: ${error.message}`, [], "error");
  }
}

async function retryExecution(executionId, failedStep, live) {
  setAvatarState("thinking");
  const board = live || createLiveTimeline();
  try {
    let data = null;
    try {
      data = await streamRequest(`/api/executions/${executionId}/retry/stream`, {
        tool: failedStep && failedStep.tool,
      }, board);
    } catch (_error) {
      data = await api(`/api/executions/${executionId}/retry`, {
        method: "POST",
        body: JSON.stringify({ tool: failedStep && failedStep.tool }),
      });
      hydrateTimelineFromExecution(board, data.execution);
    }
    if (data && data.reply) {
      addMessage("assistant", data.reply, data.tool_calls || []);
      if (state.voiceOutput) {
        speakAssistantReply(data.reply);
      } else {
        setAvatarState("idle");
      }
    }
    await loadActivity();
    await loadMemory();
  } catch (error) {
    setAvatarState("error");
    addMessage("assistant", `Error: ${error.message}`, [], "error");
  }
}

async function readSSE(response, onEvent) {
  if (!response.body || !response.body.getReader) {
    const text = await response.text();
    text.split("\n\n").forEach((block) => {
      block.split("\n").forEach((line) => {
        if (line.startsWith("data:")) onEvent(JSON.parse(line.slice(5).trim()));
      });
    });
    return;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const chunk = await reader.read();
    if (chunk.done) break;
    buffer += decoder.decode(chunk.value, { stream: true });
    let split;
    while ((split = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, split);
      buffer = buffer.slice(split + 2);
      block.split("\n").forEach((line) => {
        if (!line.startsWith("data:")) return;
        onEvent(JSON.parse(line.slice(5).trim()));
      });
    }
  }
}

async function streamRequest(path, payload, live) {
  if (state.abort) {
    try { state.abort.abort(); } catch (_e) {}
  }
  const controller = new AbortController();
  state.abort = controller;
  const timer = setTimeout(() => controller.abort("timeout"), 90000);
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(errorMessage(data, response.statusText || "Stream failed"));
    }
    let result = null;
    let ended = false;
    await readSSE(response, (event) => {
      live.applyEvent(event);
      if (event.type === "thinking") setAvatarState("thinking");
      if (event.type === "result") result = event;
      if (event.type === "stream_end" || event.type === "final_response" || event.type === "error") ended = true;
    });
    if (!result && !ended) throw new Error("The response ended without a result. Tap retry.");
    return result;
  } finally {
    clearTimeout(timer);
    if (state.abort === controller) state.abort = null;
  }
}

async function resolveExecution(executionId, approved, live) {
  setSending(true);
  setAvatarState("thinking");
  const board = live || createLiveTimeline();
  try {
    let data = null;
    try {
      data = await streamRequest(`/api/executions/${executionId}/approval/stream`, { approved }, board);
    } catch (_error) {
      data = await api(`/api/executions/${executionId}/approval`, {
        method: "POST",
        body: JSON.stringify({ approved }),
      });
      hydrateTimelineFromExecution(board, data.execution);
    }
    if (data && data.reply) {
      addMessage("assistant", data.reply, data.tool_calls || []);
      if (state.voiceOutput) {
        speakAssistantReply(data.reply);
      } else {
        setAvatarState("idle");
      }
    }
    await loadActivity();
    await loadMemory();
  } catch (error) {
    setAvatarState("error");
    addMessage("assistant", `Error: ${error.message}`, [], "error");
  } finally {
    setSending(false);
  }
}

async function reveal(body, text) {
  if (state.reduceMotion || !text || text.length < 24) {
    body.textContent = text;
    return;
  }
  body.textContent = "";
  const step = Math.max(2, Math.ceil(text.length / 90));
  for (let i = 0; i < text.length; i += step) {
    body.textContent = text.slice(0, i + step);
    els.log.scrollTop = els.log.scrollHeight;
    await new Promise((resolve) => setTimeout(resolve, 12));
  }
  body.textContent = text;
}

function setSending(sending) {
  state.sending = sending;
  els.prompt.disabled = false;
  els.send.disabled = false;
  els.send.textContent = sending ? "Stop" : "Send";
  els.composer.setAttribute("aria-busy", sending ? "true" : "false");
}

async function loadHealth() {
  try {
    const health = await api("/health");
    const diagnostics = await api("/api/diagnostics").catch(() => null);
    const degraded = diagnostics && diagnostics.degraded_mode;
    els.health.textContent = health.llm_configured ? "online" : "local";
    if (degraded) els.health.textContent += " · degraded";
    els.health.className = degraded ? "dot warn" : "dot ok";
    els.mode.textContent = "AI Assistant";
    const versionEl = document.getElementById("status-version");
    const modelEl = document.getElementById("status-model");
    if (versionEl) versionEl.textContent = health.version || "22.0.0";
    if (modelEl) modelEl.textContent = health.llm_configured ? "CONNECTED" : "KRYPTON CORE";
    els.tools.innerHTML = "";
    if (els.toolStatus) els.toolStatus.innerHTML = "";
    (health.tools || []).forEach((name) => {
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.textContent = name;
      els.tools.appendChild(chip);
      if (!els.toolStatus) return;
      const row = document.createElement("div");
      row.className = "activity-item";
      row.innerHTML = `<b>${name}</b> ready`;
      els.toolStatus.appendChild(row);
    });
  } catch (_error) {
    els.health.textContent = "offline";
    els.health.className = "dot bad";
  }
  await loadOperatorPresence();
  await loadApprovalQueue();
  await loadJobs();
  await loadSuggestions();
  await renderVitals();
}

async function loadOperatorPresence() {
  if (!els.operatorPresence) return;
  try {
    const data = await api("/api/operator");
    const label = data.operator_state || "IDLE";
    const extra = data.pending_approvals ? ` · ${data.pending_approvals} wait` : "";
    els.operatorPresence.textContent = label + extra;
    renderOperatorPanel({
      operator_state: label,
      intent: data.intent,
      goal: data.goal,
      risk_level: data.risk_level,
      approval: data.approval_required ? "required" : "none",
      plan: data.plan || [],
      subgoals: data.subgoals || [],
      capabilities: data.capabilities || [],
      policy: data.policy,
    });
    renderVerification(data.verification);
    renderContextDigest(data.context_digest);
  } catch (_error) {
    els.operatorPresence.textContent = "IDLE";
  }
}

async function loadApprovalQueue() {
  if (!els.approvalQueue) return;
  try {
    const data = await api("/api/approvals");
    const items = data.approvals || [];
    if (!items.length) {
      els.approvalQueue.classList.add("muted");
      els.approvalQueue.textContent = "No pending approvals.";
      return;
    }
    els.approvalQueue.classList.remove("muted");
    els.approvalQueue.innerHTML = items.map((item) => `
      <div class="approval-item" data-exec="${escapeHtml(item.id)}">
        <div><b>#${escapeHtml(String(item.run_seq || ""))}</b> ${escapeHtml(item.tool || "change")} ${escapeHtml(item.pending && item.pending.path ? item.pending.path : "")}</div>
        <div>
          <button class="tiny" data-approve="yes" type="button">APPROVE</button>
          <button class="tiny ghost" data-approve="no" type="button">REJECT</button>
        </div>
      </div>`).join("");
    els.approvalQueue.querySelectorAll(".approval-item").forEach((row) => {
      row.querySelectorAll("[data-approve]").forEach((btn) => {
        btn.onclick = async () => {
          await resolveExecution(row.dataset.exec, btn.dataset.approve === "yes");
          await loadApprovalQueue();
          await loadOperatorPresence();
          await loadRunHistory();
        };
      });
    });
  } catch (error) {
    els.approvalQueue.textContent = error.message;
  }
}

async function loadJobs() {
  if (!els.jobList) return;
  try {
    const data = await api("/api/jobs");
    const jobs = data.jobs || [];
    if (!jobs.length) {
      els.jobList.classList.add("muted");
      els.jobList.textContent = "No recorded jobs.";
      return;
    }
    els.jobList.classList.remove("muted");
    els.jobList.innerHTML = jobs.map((job) => `<div class="job-item"><b>${escapeHtml(job.kind)}</b> ${escapeHtml(job.status)} · ${escapeHtml(job.title)}${job.status === "cancelled" ? "" : ` <button class="tiny" data-start="${escapeHtml(job.id)}" type="button">Start</button>`}</div>`).join("");
    els.jobList.querySelectorAll("[data-start]").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/jobs/${btn.dataset.start}/start`, { method: "POST", body: JSON.stringify({ session_id: state.sessionId }) });
        await loadJobs();
        await loadOperatorPresence();
        await loadRunHistory();
        if (state.view === "command") renderCommand();
      };
    });
  } catch (error) {
    els.jobList.textContent = error.message;
  }
}

function renderVerification(verification) {
  if (!els.verificationPanel) return;
  const last = verification && (verification.last || (verification.items || [])[(verification.items || []).length - 1]);
  if (!last) {
    els.verificationPanel.classList.add("muted");
    els.verificationPanel.textContent = "No verification yet.";
    return;
  }
  els.verificationPanel.classList.remove("muted");
  els.verificationPanel.innerHTML = `<div class="kv"><span>EXPECTED</span><span>${escapeHtml(last.expected || "—")}</span><span>OBSERVED</span><span>${escapeHtml(last.observed || "—")}</span><span>PASSED</span><span>${last.passed ? "yes" : "no"}</span></div>`;
}

function renderContextDigest(digest) {
  if (!els.contextDigest) return;
  if (!digest) {
    els.contextDigest.classList.add("muted");
    els.contextDigest.textContent = "No context digest.";
    return;
  }
  els.contextDigest.classList.remove("muted");
  const caps = (digest.capabilities || []).slice(0, 8).join(" · ");
  els.contextDigest.innerHTML = `<div class="kv">
    <span>SESSION</span><span>${escapeHtml(String(digest.session_messages ?? 0))}</span>
    <span>FACTS</span><span>${escapeHtml(String(digest.memories ?? 0))}</span>
    <span>RUNS</span><span>${escapeHtml(String(digest.recent_executions ?? 0))}</span>
    <span>FAILED</span><span>${escapeHtml(String(digest.failed_runs ?? 0))}</span>
    <span>APPROVALS</span><span>${escapeHtml(String(digest.pending_approvals ?? 0))}</span>
    <span>JOBS</span><span>${escapeHtml(String(digest.jobs ?? 0))}</span>
    <span>FILES</span><span>${escapeHtml(String(digest.workspace_files ?? 0))}</span>
    <span>CAPABILITIES</span><span>${escapeHtml(caps || "—")}</span>
  </div>`;
}

async function loadSuggestions() {
  try {
    return await api("/api/suggestions");
  } catch (_error) {
    return { items: [] };
  }
}

function bindSuggestionButtons(root, items) {
  if (!root) return;
  root.querySelectorAll("[data-kind]").forEach((btn) => {
    btn.onclick = async () => {
      const kind = btn.dataset.kind;
      if (kind === "start_job" && btn.dataset.job) {
        await api(`/api/jobs/${btn.dataset.job}/start`, { method: "POST", body: JSON.stringify({ session_id: state.sessionId }) });
        await loadJobs();
        await loadOperatorPresence();
        if (state.view === "command") renderCommand();
        return;
      }
      if (kind === "resume_approval" && btn.dataset.exec) {
        document.querySelector(".os").classList.add("show-inspector");
        await loadApprovalQueue();
        return;
      }
      if (kind === "retry_failed" && btn.dataset.exec) {
        await api(`/api/executions/${btn.dataset.exec}/retry`, { method: "POST", body: "{}" });
        await loadOperatorPresence();
        await loadRunHistory();
        return;
      }
      if (btn.dataset.href === "#workspace") setView("workspace");
    };
  });
}

async function loadSuggestionButtons(root) {
  if (!root) return;
  const data = await loadSuggestions();
  const items = data.items || [];
  if (!items.length) {
    root.innerHTML = '<p class="muted">No backend suggestions.</p>';
    return;
  }
  root.innerHTML = items.map((item) => `<button type="button" class="suggestion" data-kind="${escapeHtml(item.kind)}" data-job="${escapeHtml(item.job_id || "")}" data-exec="${escapeHtml(item.execution_id || "")}" data-href="${escapeHtml(item.href || "")}">${escapeHtml(item.title)} · ${escapeHtml((item.detail || "").slice(0, 80))}</button>`).join("");
  bindSuggestionButtons(root, items);
}

async function loadMemoryLayers() {
  if (!els.memoryLayers) return;
  try {
    const data = await api(`/api/memory?session_id=${encodeURIComponent(state.sessionId || "")}`);
    const layers = data.layers || {};
    const order = ["session", "persistent", "runs", "workspace"];
    els.memoryLayers.classList.remove("muted");
    els.memoryLayers.innerHTML = order.map((key) => {
      const layer = layers[key] || { label: key.toUpperCase(), count: 0, items: [] };
      const preview = (layer.items || []).slice(0, 3).map((item) => {
        if (item.path) return item.path;
        if (item.key) return `${item.key}`;
        if (item.intent) return `#${item.run_seq || ""} ${item.operator_state || ""}`;
        return `${item.role || ""} ${(item.content || "").slice(0, 40)}`;
      }).join(" · ") || "empty";
      return `<div class="layer-block"><h3>${escapeHtml(layer.label || key.toUpperCase())} · ${escapeHtml(String(layer.count || 0))}</h3><div class="muted">${escapeHtml(preview)}</div></div>`;
    }).join("");
  } catch (error) {
    els.memoryLayers.textContent = error.message;
  }
}

async function loadSessions() {
  try {
    const data = await api("/api/sessions");
    els.sessions.innerHTML = data.sessions.length ? "" : '<div class="fact">No conversations yet.</div>';
    data.sessions.forEach((session) => {
      const item = document.createElement("div");
      item.className = "session-item" + (session.id === state.sessionId ? " active" : "");
      const label = document.createElement("span");
      label.textContent = session.title;
      const rename = document.createElement("button");
      rename.className = "tiny ghost";
      rename.type = "button";
      rename.textContent = "✎";
      rename.title = "Rename";
      rename.onclick = async (event) => {
        event.stopPropagation();
        const next = window.prompt("Rename chat", session.title || "");
        if (next == null || !next.trim()) return;
        await api(`/api/sessions/${session.id}`, { method: "PATCH", body: JSON.stringify({ title: next.trim() }) });
        if (state.sessionId === session.id) {
          els.title.textContent = next.trim();
          els.context.textContent = `Session · ${next.trim()}`;
        }
        await loadSessions();
      };
      const remove = document.createElement("button");
      remove.className = "danger tiny";
      remove.type = "button";
      remove.textContent = "✕";
      remove.onclick = async (event) => {
        event.stopPropagation();
        await api(`/api/sessions/${session.id}`, { method: "DELETE" });
        if (state.sessionId === session.id) {
          state.sessionId = null;
          localStorage.removeItem("krypton.sessionId");
          els.title.textContent = TITLES[state.view];
          renderEmpty();
        }
        await loadSessions();
      };
      item.onclick = () => {
        setView("chat");
        selectSession(session.id);
      };
      item.append(label, rename, remove);
      els.sessions.appendChild(item);
    });
  } catch (error) {
    els.sessions.innerHTML = `<div class="fact">${escapeHtml(error.message)}</div>`;
  }
}

async function loadMemory(query = "", scope = "") {
  let url = `/api/memory?session_id=${encodeURIComponent(state.sessionId || "")}`;
  if (query) url += `&q=${encodeURIComponent(query)}`;
  if (scope) url += `&scope=${encodeURIComponent(scope)}`;
  const data = await api(url);
  await loadMemoryLayers();
  els.facts.innerHTML = "";
  const layerNote = document.createElement("div");
  layerNote.className = "muted";
  layerNote.textContent = "Layers: SESSION (ephemeral) · PERSISTENT (user/project/session scopes) · RUNS · WORKSPACE.";
  els.facts.appendChild(layerNote);
  const layers = data.layers || {};
  ["session", "persistent", "runs", "workspace"].forEach((key) => {
    const layer = layers[key];
    if (!layer) return;
    const heading = document.createElement("h2");
    heading.textContent = `${layer.label} · ${layer.count}`;
    els.facts.appendChild(heading);
    if (!(layer.items || []).length) {
      const empty = document.createElement("div");
      empty.className = "fact muted";
      empty.textContent = "empty";
      els.facts.appendChild(empty);
    }
    (layer.items || []).slice(0, 12).forEach((item) => {
      const row = document.createElement("div");
      row.className = "fact";
      if (item.key) {
        const scopeBadge = item.scope ? `<span class="chip" style="margin-right:6px">${escapeHtml(item.scope)}</span>` : "";
        const catBadge = item.category ? `<span class="muted" style="margin-right:6px">(${escapeHtml(item.category)})</span>` : "";
        row.innerHTML = `<span>${scopeBadge}${catBadge}<strong>${escapeHtml(item.key)}</strong>: ${escapeHtml(item.value || "")}</span>`;
        const remove = document.createElement("button");
        remove.className = "danger tiny";
        remove.type = "button";
        remove.textContent = "✕";
        remove.onclick = async () => {
          await api(`/api/memory/${encodeURIComponent(item.key)}`, { method: "DELETE" });
          await loadMemory(query, scope);
        };
        row.appendChild(remove);
      } else if (item.path) row.textContent = item.path;
      else if (item.intent) row.textContent = `#${item.run_seq || ""} ${item.operator_state || ""} ${item.intent || ""}`;
      else row.textContent = `${item.role || ""} ${(item.content || "")}`;
      els.facts.appendChild(row);
    });
  });
}

function paintMessages(messages) {
  els.log.innerHTML = "";
  if (!messages.length) return renderEmpty();
  messages.forEach((message) => addMessage(message.role, message.content, (message.meta && message.meta.tool_calls) || []));
}

async function selectSession(sessionId) {
  state.sessionId = sessionId;
  localStorage.setItem("krypton.sessionId", sessionId);
  const data = await api(`/api/sessions/${sessionId}/messages`);
  els.title.textContent = data.session.title;
  els.context.textContent = `Session · ${data.session.title}`;
  paintMessages(data.messages);
  await loadSessions();
  closeRail();
}

async function restoreSession() {
  if (!state.sessionId) {
    els.title.textContent = TITLES[state.view];
    renderEmpty();
    return;
  }
  try {
    await selectSession(state.sessionId);
  } catch (_error) {
    state.sessionId = null;
    localStorage.removeItem("krypton.sessionId");
    els.title.textContent = TITLES[state.view];
    renderEmpty();
  }
}

async function startNewSession() {
  state.sessionId = null;
  localStorage.removeItem("krypton.sessionId");
  setView("chat");
  els.title.textContent = TITLES.chat;
  els.context.textContent = "New conversation";
  renderEmpty();
  await loadSessions();
  els.prompt.focus();
}

function userVisibleReply(text) {
  const raw = String(text || "");
  if (state.developer) return raw;
  const cut = raw.search(/\n(?:UNDERSTOOD:|PLAN:|ACTION:|RESULT:|NEXT:|POLICY:)/);
  return (cut >= 0 ? raw.slice(0, cut) : raw).trim() || raw;
}

async function sendMessage(raw, source = "typed") {
  const message = (raw || "").trim();
  if (state.sending) {
    if (state.abort) state.abort.abort("cancelled");
    setSending(false);
    setAvatarState("idle");
    return;
  }
  if (!message && !state.attachments.length) return;
  setView("chat");
  setSending(true);
  setAvatarState("thinking");
  VoiceProvider.stopSpeaking();
  els.prompt.value = "";
  addMessage("user", message || "(attachment)");
  const attachments = state.attachments.splice(0, state.attachments.length);
  renderAttachTray();
  const live = createLiveTimeline();
  try {
    let data = null;
    const payload = { message: message || "Please review the attached file.", session_id: state.sessionId, source, attachments };
    try {
      data = await streamRequest("/api/chat/stream", payload, live);
    } catch (_error) {
      data = await api("/api/chat", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      hydrateTimelineFromExecution(live, data.execution);
    }
    if (!data) throw new Error("No execution result");
    state.sessionId = data.session.id;
    localStorage.setItem("krypton.sessionId", state.sessionId);
    if (data.tool_calls && data.tool_calls.length) {
      addMessage("tool", data.tool_calls.map((t) => `${t.name}: ${t.ok === false ? "failed" : t.ok ? "ok" : (t.status || "queued")}`).join(" · "), data.tool_calls);
    }
    if (data.execution && data.execution.status === "awaiting_approval") {
      live.showApproval(data.execution);
    }
    if (data.execution) {
      const op = data.execution.operator || {};
      renderOperatorPanel({
        operator_state: data.execution.operator_state || "COMPLETED",
        intent: data.execution.intent,
        goal: op.goal,
        plan: data.execution.plan || op.planned_steps,
        risk_level: op.risk_level,
        approval: data.execution.status === "awaiting_approval" ? "required" : "none",
        tool: (data.execution.pending && data.execution.pending.name) || "",
      });
    }
    const shown = addMessage("assistant", "", data.tool_calls || []);
    shown.body.textContent = userVisibleReply(data.reply || "");
    els.title.textContent = data.session.title;
    els.context.textContent = `Session · ${data.session.title}`;

    if ((state.voiceOutput || state.voiceMode) && data.reply) {
      speakAssistantReply(data.reply);
    } else {
      onVoiceTurnComplete();
    }

    await loadSessions();
    await loadMemory();
    await loadActivity();
    await loadRunHistory();
    await loadOperatorPresence();
    await loadApprovalQueue();
    await loadJobs();
    if (window.KryptonSignal) window.KryptonSignal.reload();
    const usedScene = (data.tool_calls || []).some((call) => isSceneTool(call.name) && call.ok !== false);
    if (usedScene) await refreshScene(true);
    const usedCode = (data.tool_calls || []).some((call) => call.name === "build_project");
    if (usedCode) {
      const preview = ((data.tool_calls || []).find((c) => c.name === "build_project") || {}).result;
      if (preview && preview.preview) {
        state.filePath = preview.preview;
        if (!state.tabs.includes(preview.preview)) state.tabs.push(preview.preview);
      }
    }
  } catch (error) {
    live.applyEvent({ type: "error", message: error.message });
    els.prompt.value = message;
    setAvatarState("error");
    addMessage("assistant", error.message === "timeout" || /abort/i.test(error.message) ? "That took too long. I stopped thinking — retry when you're ready." : `Error: ${error.message}`, [], "error");
    if (state.voiceMode) scheduleListen(700);
  } finally {
    setSending(false);
    if (state.avatarState === "thinking" || state.avatarState === "working") setAvatarState("idle");
    els.prompt.focus();
  }
}

async function loadActivity() {
  try {
    const data = await api("/api/activity");
    els.activity.innerHTML = data.activity.length ? "" : '<div class="activity-item">Idle.</div>';
    data.activity.slice(0, 14).forEach((item) => {
      const row = document.createElement("div");
      row.className = "activity-item";
      row.innerHTML = `<b>${escapeHtml(item.kind)}</b> ${escapeHtml(item.title)} ${item.ok ? "" : "· fail"}`;
      els.activity.appendChild(row);
    });
  } catch (error) {
    els.activity.textContent = error.message;
  }
}

async function renderCommand() {
  const root = document.getElementById("view-command");
  const [status, operator, suggestions] = await Promise.all([
    api("/api/status"),
    api("/api/operator"),
    loadSuggestions(),
  ]);
  const c = status.counts;
  const session = status.current_session;
  const task = status.active_task;
  const activity = status.recent_activity || [];
  const jobs = status.jobs || [];
  const subgoals = operator.subgoals || [];
  const digest = operator.context_digest || {};
  const verification = operator.verification && (operator.verification.last || (operator.verification.items || [])[0]);
  root.innerHTML = `
    <div class="panel-head">
      <h2>Command center</h2>
      <span class="muted">${escapeHtml(status.mode)} · ${escapeHtml(status.model)}</span>
    </div>
    <p class="lede">JARVIS workspace. Voice or text — the same local pipeline plans, checks permissions, and updates this machine.</p>
    <section class="operator-hud" id="operator-hud">
      <div class="kv">
        <span>STATE</span><span>${escapeHtml(operator.operator_state || "IDLE")}</span>
        <span>INTENT</span><span>${escapeHtml(operator.intent || "—")}</span>
        <span>PLAN</span><span>${escapeHtml((operator.plan || []).map((step) => step.name || step).filter(Boolean).join(" → ") || "—")}</span>
        <span>RISK</span><span>${escapeHtml(operator.risk_level || "—")}</span>
        <span>TOOLS</span><span>${escapeHtml((operator.capabilities || status.tools || []).slice(0, 8).join(" · ") || "—")}</span>
        <span>CONTEXT</span><span>session ${escapeHtml(String(digest.session_messages ?? 0))} · files ${escapeHtml(String(digest.workspace_files ?? c.files))} · jobs ${escapeHtml(String(digest.jobs ?? jobs.length))} · wait ${escapeHtml(String((status.pending_approvals || []).length))}</span>
        <span>VERIFY</span><span>${verification ? `${escapeHtml(verification.passed ? "passed" : "failed")} · ${escapeHtml((verification.observed || "").slice(0, 80))}` : "—"}</span>
      </div>
      <div class="subgoal-list">${subgoals.map((sg) => `<div class="subgoal-row"><b>${escapeHtml(sg.status || "")}</b> ${escapeHtml(sg.capability || sg.title || "")} ${escapeHtml(sg.risk || "")} ${(sg.depends_on || []).length ? "← " + escapeHtml((sg.depends_on || []).join(",")) : ""}</div>`).join("") || '<p class="muted">No subgoals on the current run.</p>'}</div>
    </section>
    <div class="module-grid">
      <article class="card" data-go="chat">
        <h3>Operator</h3>
        <div class="stat">${escapeHtml(operator.operator_state || "IDLE")}</div>
        <p class="muted">${escapeHtml(operator.goal || "No live run")} · ${(status.pending_approvals || []).length} waiting</p>
      </article>
      <article class="card" data-go="chat">
        <h3>AI status</h3>
        <div class="stat">${escapeHtml(status.mode)}</div>
        <p class="muted">${escapeHtml(status.model)}${status.search_enabled ? " · search on" : " · search off"}</p>
      </article>
      <article class="card" data-go="chat">
        <h3>Current session</h3>
        <p class="muted">${session ? escapeHtml(session.title) : "No conversation in progress"}</p>
      </article>
      <article class="card" data-go="plans">
        <h3>Active task</h3>
        <p class="muted">${task ? `${escapeHtml(task.title)} · ${escapeHtml(task.priority || "normal")}` : "No open task"}</p>
      </article>
      <article class="card" data-go="memory">
        <h3>Memory</h3>
        <div class="stat">${c.facts}</div>
        <p class="muted">searchable long-term facts</p>
      </article>
      <article class="card" data-go="workspace">
        <h3>Project</h3>
        <div class="stat">${c.files}</div>
        <p class="muted">${c.open_tasks} open tasks · ${c.sessions} sessions</p>
      </article>
      <article class="card" data-go="signal">
        <h3>3D Creator</h3>
        <div class="stat">${escapeHtml(String((status.scene && status.scene.object_count) || 0))}</div>
        <p class="muted">${escapeHtml((status.scene && status.scene.selected_name) || "empty holographic scene")}</p>
      </article>
      <article class="card" data-go="systems">
        <h3>Systems</h3>
        <div class="stat">${c.tools}</div>
        <p class="muted">${(status.tools || []).slice(0, 4).map(escapeHtml).join(" · ")}</p>
      </article>
    </div>
    <div class="split-panels">
      <section>
        <h2>Run history</h2>
        <div id="command-runs" class="live-list"></div>
        <button class="tiny" data-go="chat" type="button">Open console</button>
      </section>
      <section>
        <h2>Jobs</h2>
        <div class="live-list">${jobs.slice(0, 6).map((job) => `<div class="activity-item"><b>${escapeHtml(job.kind)}</b> ${escapeHtml(job.status)} · ${escapeHtml(job.title)} ${job.status === "cancelled" ? "" : `<button class="tiny" data-start="${escapeHtml(job.id)}" type="button">Start</button>`}</div>`).join("") || '<p class="muted">No recorded jobs.</p>'}</div>
      </section>
      <section>
        <h2>Suggestions</h2>
        <div id="command-suggestions" class="suggestions"></div>
        <div class="suggestions" style="margin-top:8px">
          <button class="suggestion" data-go="chat" type="button">Open console</button>
          <button class="suggestion" data-go="workspace" type="button">Workspace</button>
        </div>
      </section>
    </div>`;
  root.querySelectorAll("[data-go]").forEach((el) => { el.onclick = () => setView(el.dataset.go); });
  root.querySelectorAll("[data-start]").forEach((btn) => {
    btn.onclick = async () => {
      await api(`/api/jobs/${btn.dataset.start}/start`, { method: "POST", body: JSON.stringify({ session_id: state.sessionId }) });
      await renderCommand();
      await loadJobs();
      await loadOperatorPresence();
    };
  });
  const suggestionBox = document.getElementById("command-suggestions");
  if (suggestionBox) {
    const items = suggestions.items || [];
    suggestionBox.innerHTML = items.length
      ? items.map((item) => `<button type="button" class="suggestion" data-kind="${escapeHtml(item.kind)}" data-job="${escapeHtml(item.job_id || "")}" data-exec="${escapeHtml(item.execution_id || "")}" data-href="${escapeHtml(item.href || "")}">${escapeHtml(item.title)}</button>`).join("")
      : '<p class="muted">No backend suggestions.</p>';
    bindSuggestionButtons(suggestionBox, items);
  }
  try {
    const runs = (await api("/api/executions?limit=6")).executions || [];
    const box = document.getElementById("command-runs");
    if (box) {
      box.innerHTML = runs.length
        ? runs.map((run) => `<div class="activity-item" data-run="${escapeHtml(run.id)}"><b>#${escapeHtml(String(run.run_seq || ""))}</b> ${escapeHtml(run.operator_state || run.run_state || run.status)} · ${escapeHtml(formatRunTime(run.updated_at))}</div>`).join("")
        : '<p class="muted">No executions yet.</p>';
      box.querySelectorAll("[data-run]").forEach((row) => { row.onclick = () => openRunReplay(row.dataset.run); });
    }
  } catch (_error) {
    const box = document.getElementById("command-runs");
    if (box) box.innerHTML = '<p class="muted">Run history unavailable.</p>';
  }
}

async function renderWorkspace() {
  const root = document.getElementById("view-workspace");
  const [status, files, tasks, news, memory] = await Promise.all([
    api("/api/status"),
    api("/api/workspace/files"),
    api("/api/tasks"),
    api("/api/news?q=artificial%20intelligence").catch(() => ({ items: [] })),
    api("/api/memory").catch(() => ({ facts: [] })),
  ]);
  const fileItems = files.files || [];
  const notes = fileItems.filter((f) => f.kind === "file" && (f.path.startsWith("notes/") || f.path.endsWith(".md")));
  const codeFiles = fileItems.filter((f) => f.kind === "file");
  const openTasks = tasks.tasks.filter((t) => t.status === "open");
  root.innerHTML = `
    <div class="panel-head"><h2>Workspace</h2><span class="muted">one project surface · files · notes · tasks · research · chat</span></div>
    <div class="workbench">
      <section class="panel">
        <h2>Project files</h2>
        <div class="file-list compact">${codeFiles.slice(0, 12).map((file) => `<div class="file-item" data-open="${escapeHtml(file.path)}">${escapeHtml(file.path)}</div>`).join("") || '<p class="muted">No files yet.</p>'}</div>
        <button class="tiny" data-go="code" type="button">Open code workspace</button>
      </section>
      <section class="panel">
        <h2>Notes</h2>
        <div class="live-list">${notes.map((file) => `<div class="activity-item" data-open="${escapeHtml(file.path)}">${escapeHtml(file.path)}</div>`).join("") || '<p class="muted">Add notes/inbox.md or any markdown file.</p>'}</div>
        <button class="tiny" data-go="memory" type="button">Memory</button>
      </section>
      <section class="panel">
        <h2>Tasks</h2>
        <div class="live-list">${openTasks.slice(0, 6).map((task) => `<div class="activity-item"><b>${escapeHtml(task.priority || "normal")}</b> ${escapeHtml(task.title)}</div>`).join("") || '<p class="muted">No open tasks.</p>'}</div>
        <button class="tiny" data-go="plans" type="button">Plans</button>
      </section>
      <section class="panel">
        <h2>Research</h2>
        <div class="live-list">${(news.items || []).slice(0, 4).map((item) => `<div class="activity-item"><b>${escapeHtml(item.source)}</b> ${escapeHtml(item.title)}</div>`).join("") || '<p class="muted">Pulse feed empty.</p>'}</div>
        <button class="tiny" data-go="pulse" type="button">Open pulse</button>
      </section>
      <section class="panel">
        <h2>Conversation</h2>
        <p class="muted">${status.current_session ? escapeHtml(status.current_session.title) : "Start from the console."}</p>
        <p class="muted">${status.counts.sessions} sessions · ${memory.facts.length} memories</p>
        <button class="tiny" data-go="chat" type="button">Open console</button>
      </section>
      <section class="panel">
        <h2>Signal</h2>
        <p class="muted">Holographic 3D creator. Voice and text edit the same scene.</p>
        <button class="tiny" data-go="signal" type="button">Enter signal space</button>
      </section>
    </div>`;
  root.querySelectorAll("[data-go]").forEach((el) => { el.onclick = () => setView(el.dataset.go); });
  root.querySelectorAll("[data-open]").forEach((el) => {
    el.onclick = () => { state.filePath = el.dataset.open; setView("code"); };
  });
}

async function openFile(path, kind) {
  if (kind === "dir") return;
  if (state.filePath && document.getElementById("editor")) {
    state.buffers[state.filePath] = document.getElementById("editor").value;
  }
  state.filePath = path;
  if (!state.tabs.includes(path)) state.tabs.push(path);
  await renderCode();
}

async function renderCode() {
  const root = document.getElementById("view-code");
  const listing = await api("/api/workspace/files");
  const files = listing.files;
  if (!files.find((item) => item.path === state.filePath && item.kind === "file")) {
    const first = files.find((item) => item.kind === "file");
    if (first) state.filePath = first.path;
  }
  let content = state.buffers[state.filePath];
  if (content == null) {
    try {
      content = (await api(`/api/workspace/file?path=${encodeURIComponent(state.filePath)}`)).content;
      state.buffers[state.filePath] = content;
    } catch (_error) {
      content = "";
    }
  }
  const dirty = !!state.dirty[state.filePath];
  root.innerHTML = `
    <div class="code-layout">
      <div class="file-list">
        <h2>Explorer</h2>
        ${files.map((file) => `<div class="file-item${file.path === state.filePath ? " active" : ""}" data-path="${escapeHtml(file.path)}" data-kind="${file.kind}" style="padding-left:${10 + (file.depth || 0) * 12}px">${file.kind === "dir" ? "▸ " : ""}${escapeHtml(file.name)}</div>`).join("")}
        <form id="new-file" class="split-form">
          <input id="new-path" placeholder="path or folder/" />
          <button type="submit">Create</button>
        </form>
      </div>
      <div class="editor-pane">
        <div class="tabs">${state.tabs.map((tab) => `<div class="tab${tab === state.filePath ? " active" : ""}" data-tab="${escapeHtml(tab)}">${escapeHtml(tab)}${state.dirty[tab] ? ' <span class="dirty">●</span>' : ""}<button class="tab-close" data-close="${escapeHtml(tab)}" type="button" aria-label="Close">×</button></div>`).join("")}</div>
        <div class="editor-meta muted">${escapeHtml(state.filePath)} · ${dirty ? "unsaved" : "saved"} · no language server</div>
        <textarea id="editor" class="editor" spellcheck="false"></textarea>
        <div class="code-actions">
          <button id="save-file" type="button">Save</button>
          <button id="run-file" type="button">Run</button>
          <button id="stop-file" type="button">Stop</button>
          <button id="test-file" type="button">Test</button>
          <button id="preview-file" type="button">Preview</button>
          <button id="ai-file" type="button">Ask KRyPTON</button>
        </div>
        <form class="term-form" id="term-form"><input id="term-cmd" placeholder="ls, pwd, python3 main.py, pytest" /><button type="submit">Run command</button></form>
        <pre id="term-out" class="term">console · sandboxed binaries only</pre>
      </div>
      <div class="preview-pane">
        <h2>Live preview</h2>
        <iframe id="live-preview" title="Live preview" sandbox="allow-scripts allow-forms"></iframe>
      </div>
    </div>`;
  const editor = document.getElementById("editor");
  editor.value = content;
  editor.oninput = () => {
    state.dirty[state.filePath] = true;
    state.buffers[state.filePath] = editor.value;
    const meta = root.querySelector(".editor-meta");
    if (meta) meta.textContent = `${state.filePath} · unsaved · no language server`;
  };
  root.querySelectorAll(".file-item").forEach((item) => {
    item.onclick = () => openFile(item.dataset.path, item.dataset.kind);
  });
  root.querySelectorAll(".tab").forEach((tab) => {
    tab.onclick = (event) => {
      if (event.target.dataset.close) return;
      openFile(tab.dataset.tab, "file");
    };
  });
  root.querySelectorAll("[data-close]").forEach((btn) => {
    btn.onclick = (event) => {
      event.stopPropagation();
      const path = btn.dataset.close;
      state.tabs = state.tabs.filter((tab) => tab !== path);
      delete state.buffers[path];
      delete state.dirty[path];
      if (state.filePath === path) state.filePath = state.tabs[0] || "main.py";
      renderCode();
    };
  });
  document.getElementById("new-file").onsubmit = async (event) => {
    event.preventDefault();
    const path = document.getElementById("new-path").value.trim();
    if (!path) return;
    if (path.endsWith("/")) await api("/api/workspace/mkdir", { method: "POST", body: JSON.stringify({ path: path.replace(/\/$/, "") }) });
    else {
      await api("/api/workspace/file", { method: "PUT", body: JSON.stringify({ path, content: "" }) });
      state.filePath = path;
      state.buffers[path] = "";
      if (!state.tabs.includes(path)) state.tabs.push(path);
    }
    await renderCode();
  };
  document.getElementById("save-file").onclick = async () => {
    await api("/api/workspace/file", { method: "PUT", body: JSON.stringify({ path: state.filePath, content: editor.value }) });
    state.dirty[state.filePath] = false;
    state.buffers[state.filePath] = editor.value;
    await loadActivity();
    await renderCode();
  };
  const runTerm = async (command) => {
    const out = document.getElementById("term-out");
    try {
      const result = await api("/api/workspace/terminal", { method: "POST", body: JSON.stringify({ command }) });
      out.textContent = `$ ${result.command}\n${result.stdout || ""}${result.stderr || ""}\nexit ${result.code}`;
    } catch (error) {
      out.textContent = `error: ${error.message}`;
    }
    await loadActivity();
  };
  document.getElementById("run-file").onclick = () => runTerm(state.filePath.endsWith(".py") ? `python3 ${state.filePath}` : "ls");
  document.getElementById("test-file").onclick = () => runTerm("pytest -q");
  document.getElementById("ai-file").onclick = () => sendMessage(`Explain and review this workspace file ${state.filePath}:\n\n${editor.value.slice(0, 2500)}`);
  const previewBtn = document.getElementById("preview-file");
  if (previewBtn) previewBtn.onclick = () => previewActiveFile(editor.value);
  const stopBtn = document.getElementById("stop-file");
  if (stopBtn) {
    stopBtn.onclick = () => {
      const frame = document.getElementById("live-preview");
      if (frame) frame.srcdoc = "<!doctype html><html><body style='background:#020617;color:#9fb4d8;font-family:sans-serif;padding:24px'>Preview stopped.</body></html>";
    };
  }
  if (/\.html?$/i.test(state.filePath || "")) previewActiveFile(editor.value);
  document.getElementById("term-form").onsubmit = async (event) => {
    event.preventDefault();
    const command = document.getElementById("term-cmd").value.trim();
    if (!command) return;
    await runTerm(command);
  };
}

async function renderPulse(query = "artificial intelligence") {
  const root = document.getElementById("view-pulse");
  root.innerHTML = `<p class="muted">Loading live sources…</p>`;
  try {
    const data = await api(`/api/news?q=${encodeURIComponent(query)}`);
    const items = data.items || [];
    root.innerHTML = `
      <div class="panel-head"><h2>Pulse</h2><span class="muted">${escapeHtml(data.status)}${(data.errors || []).length ? " · fallback used" : ""}</span></div>
      <form id="pulse-form" class="split-form">
        <input id="pulse-q" value="${escapeHtml(query)}" />
        <button type="submit">Search</button>
        <button id="pulse-refresh" class="tiny" type="button">Refresh</button>
      </form>
      <div class="pulse-layout">
        <div class="news-grid">
          ${items.map((item, index) => `
            <article class="news-item" data-index="${index}">
              <div class="row">
                <a href="${escapeHtml(item.url)}" target="_blank" rel="noreferrer">${escapeHtml(item.title)}</a>
        <button class="read-aloud-btn" data-speak="${index}" type="button" title="Read Aloud">Read article</button>
                <button class="read-aloud-btn" data-open="${index}" type="button">Open</button>
              </div>
              <div class="muted">${escapeHtml(item.source)} · ${escapeHtml(item.category || "live")} · ${escapeHtml((item.published_at || "").replace("T", " ").slice(0, 16))}</div>
              <p class="muted">${escapeHtml(plainText(item.snippet) || "No preview.")}</p>
            </article>`).join("") || '<p class="muted">No live results. The feed is empty or unreachable.</p>'}
        </div>
        <aside id="pulse-preview" class="panel">
          <h2>Preview</h2>
          <p class="muted">${items[0] ? escapeHtml(items[0].title) : "Select an article."}</p>
          <p class="muted">${items[0] ? `${escapeHtml(items[0].source)} · ${escapeHtml(items[0].snippet || "No snippet.")}` : ""}</p>
          ${items[0] ? `<button id="preview-speak-btn" class="tiny" type="button">🔊 Read Aloud</button>` : ""}
        </aside>
      </div>`;
    const preview = document.getElementById("pulse-preview");
    const show = (item) => {
      preview.innerHTML = `<h2>Preview</h2>
        <p><a href="${escapeHtml(item.url)}" target="_blank" rel="noreferrer">${escapeHtml(item.title)}</a></p>
        <p class="muted">Source: ${escapeHtml(item.source)} · ${escapeHtml(item.category || "live")} · ${escapeHtml(item.published_at || "")}</p>
        <p class="muted">${escapeHtml(plainText(item.snippet) || "No preview text from the source.")}</p>
        <button id="preview-speak-btn" class="tiny" type="button">🔊 Read Aloud</button>`;
      const speakBtn = document.getElementById("preview-speak-btn");
      if (speakBtn) {
        speakBtn.onclick = () => readPulseArticle(item);
      }
    };
    if (items[0]) show(items[0]);
    root.querySelectorAll(".news-item").forEach((card) => {
      card.onclick = (event) => {
        if (event.target.tagName === "A" || event.target.tagName === "BUTTON") return;
        show(items[Number(card.dataset.index)]);
      };
    });
    root.querySelectorAll("[data-speak]").forEach((btn) => {
      btn.onclick = (event) => {
        event.stopPropagation();
        const item = items[Number(btn.dataset.speak)];
        if (item) readPulseArticle(item);
      };
    });
    root.querySelectorAll("[data-open]").forEach((btn) => {
      btn.onclick = (event) => {
        event.stopPropagation();
        const item = items[Number(btn.dataset.open)];
        if (item && item.url) window.open(item.url, "_blank", "noreferrer");
      };
    });
    document.getElementById("pulse-form").onsubmit = (event) => {
      event.preventDefault();
      renderPulse(document.getElementById("pulse-q").value.trim());
    };
    document.getElementById("pulse-refresh").onclick = () => renderPulse(document.getElementById("pulse-q").value.trim());
  } catch (error) {
    root.innerHTML = `<div class="panel"><h2>Pulse unavailable</h2><p class="muted">Research feed failed: ${escapeHtml(error.message)}. Check network access to Hacker News / Wikipedia.</p></div>`;
  }
}

async function renderPlans() {
  const root = document.getElementById("view-plans");
  const [data, activity] = await Promise.all([api("/api/tasks"), api("/api/activity")]);
  const total = data.tasks.length || 1;
  const done = data.tasks.filter((t) => t.status === "done").length;
  const history = activity.activity.filter((item) => item.kind === "task" || item.kind === "plan" || /plan|task/i.test(item.title));
  root.innerHTML = `
    <div class="panel-head"><h2>Plans</h2><span class="muted">${done}/${data.tasks.length} complete</span></div>
    <div class="progress"><span style="width:${Math.round((done / total) * 100)}%"></span></div>
    <form id="task-form" class="split-form triple">
      <input id="task-title" placeholder="Task" />
      <select id="task-priority"><option value="low">low</option><option value="normal" selected>normal</option><option value="high">high</option></select>
      <button type="submit">Add</button>
    </form>
    <div class="task-list">
      ${data.tasks.map((task) => `<div class="task"><strong>${escapeHtml(task.title)}</strong><div class="muted">${escapeHtml(task.status)} · <span class="prio ${escapeHtml(task.priority || "normal")}">${escapeHtml(task.priority || "normal")}</span></div><button class="tiny" data-id="${task.id}" data-status="${task.status === "open" ? "done" : "open"}">${task.status === "open" ? "Complete" : "Reopen"}</button></div>`).join("") || '<p class="muted">No tasks. Ask the console to plan a goal.</p>'}
    </div>
    <h2>Activity history</h2>
    <div class="live-list">${history.slice(0, 8).map((item) => `<div class="activity-item"><b>${escapeHtml(item.kind)}</b> ${escapeHtml(item.title)}</div>`).join("") || '<p class="muted">Plan activity will appear after you create or complete tasks.</p>'}</div>`;
  document.getElementById("task-form").onsubmit = async (event) => {
    event.preventDefault();
    const title = document.getElementById("task-title").value.trim();
    if (!title) return;
    await api("/api/tasks", { method: "POST", body: JSON.stringify({ title, priority: document.getElementById("task-priority").value }) });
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
  const [tools, activity, status, runs, health, diagnostics, resilience] = await Promise.all([
    api("/api/tools"),
    api("/api/activity"),
    api("/api/status"),
    api("/api/executions?limit=12").catch(() => ({ executions: [] })),
    api("/api/tools/health").catch(() => ({ tools: {} })),
    api("/api/diagnostics").catch(() => null),
    api("/api/resilience").catch(() => ({ subsystems: {}, status: "healthy" })),
  ]);
  const toolRuns = activity.activity.filter((item) => item.kind === "tool" || item.kind === "terminal");
  const executions = runs.executions || [];
  const healthData = health.tools || {};
  const subsystems = (resilience && resilience.subsystems) || {};
  const dispatches = (diagnostics && diagnostics.telemetry && diagnostics.telemetry.recent_dispatches) || [];
  const latency = (diagnostics && diagnostics.telemetry && diagnostics.telemetry.latency_ms) || {};
  root.innerHTML = `
    <div class="panel-head"><h2>Systems</h2><span class="muted">${status.mode} · ${tools.tools.length} tools ready · <span class="badge ${escapeHtml((resilience && resilience.status) || "healthy")}">${escapeHtml((resilience && resilience.status) || "healthy")}</span></span></div>
    <p class="muted">Heartbeat age ${escapeHtml(String((diagnostics && diagnostics.heartbeat && diagnostics.heartbeat.age_ms) || 0))}ms · dispatch p50 ${escapeHtml(String(latency.p50 || 0))}ms · p95 ${escapeHtml(String(latency.p95 || 0))}ms</p>
    <h2>Subsystems</h2>
    <div class="task-list">${Object.keys(subsystems).map((name) => {
      const item = subsystems[name] || {};
      const resetBtn = item.status && item.status !== "healthy" ? ` <button class="tiny reset-subsystem-btn" data-reset-subsystem="${escapeHtml(name)}" type="button">Reset</button>` : "";
      return `<div class="card"><h3>${escapeHtml(name)} <span class="badge ${escapeHtml(item.status || "healthy")}">${escapeHtml(item.status || "healthy")}</span></h3><p class="muted">ok ${item.success_count || 0} · fail ${item.failure_count || 0}${item.reason ? ` · ${escapeHtml(item.reason)}` : ""}${resetBtn}</p></div>`;
    }).join("") || '<p class="muted">No subsystem telemetry yet.</p>'}</div>
    <h2>Tools</h2>
    <div class="task-list">${tools.tools.map((tool) => {
      const last = toolRuns.find((item) => (item.title || "").includes(tool.name));
      const metric = healthData[tool.name] || {};
      const statusBadge = metric.status ? ` · <span class="badge ${escapeHtml(metric.status)}">${escapeHtml(metric.status)}</span>` : "";
      const stats = metric.total_calls != null ? ` · calls: ${metric.total_calls} (fail: ${metric.failure_count || 0})` : "";
      const resetBtn = metric.tripped ? ` <button class="tiny reset-tool-btn" data-reset-tool="${escapeHtml(tool.name)}" type="button">Reset</button>` : "";
      return `<div class="card"><h3>${tool.name}${statusBadge}</h3><p class="muted">${escapeHtml(tool.description)}</p><p class="muted">${last ? `${last.ok ? "last ok" : "last failed"} · ${escapeHtml(last.detail || last.title)}` : "ready · no recent execution"}${stats}${resetBtn}</p></div>`;
    }).join("")}</div>
    <h2>Recent dispatches</h2>
    <div class="live-list">${dispatches.map((item) => `<div class="activity-item"><b>${escapeHtml(item.source || "typed")}</b> ${escapeHtml(item.modality || "text")} · ${escapeHtml(item.status || "")} · ${escapeHtml((item.message || "").slice(0, 48))}</div>`).join("") || '<p class="muted">No dispatches yet.</p>'}</div>
    <h2>Run history</h2>
    <div class="live-list">${executions.map((run) => `<div class="activity-item" data-run="${escapeHtml(run.id)}"><b>#${escapeHtml(String(run.run_seq || ""))}</b> ${escapeHtml(run.run_state || run.status)} · ${escapeHtml((run.intent || "").slice(0, 40))}</div>`).join("") || '<p class="muted">No executions yet.</p>'}</div>`;
  root.querySelectorAll("[data-run]").forEach((row) => { row.onclick = () => openRunReplay(row.dataset.run); });
  root.querySelectorAll("[data-reset-tool]").forEach((btn) => {
    btn.onclick = async () => {
      await api(`/api/tools/${encodeURIComponent(btn.dataset.resetTool)}/reset`, { method: "POST" });
      renderSystems();
    };
  });
  root.querySelectorAll("[data-reset-subsystem]").forEach((btn) => {
    btn.onclick = async () => {
      await api(`/api/resilience/${encodeURIComponent(btn.dataset.resetSubsystem)}/reset`, { method: "POST" });
      renderSystems();
    };
  });
}

async function renderSettings() {
  const root = document.getElementById("view-settings");
  const data = await api("/api/settings");
  state.revealTools = !!state.developer;
  state.reduceMotion = !!data.reduce_motion;
  document.body.classList.toggle("reduce-motion", state.reduceMotion);
  root.innerHTML = `
    <div class="panel-head"><h2>Settings</h2><span class="muted">${escapeHtml(data.provider)}</span></div>
    <form id="settings-form" class="settings-form">
      <label class="muted">Reasoning provider
        <select name="llm_provider">
          <option value="auto"${(data.llm_provider || "auto") === "auto" ? " selected" : ""}>auto (key → OpenAI-compatible, else local)</option>
          <option value="openai-compatible"${data.llm_provider === "openai-compatible" ? " selected" : ""}>openai-compatible (OpenAI, Ollama, LM Studio)</option>
          <option value="local-reasoner"${data.llm_provider === "local-reasoner" ? " selected" : ""}>krypton local reasoner</option>
        </select>
      </label>
      <label class="muted">Model<input name="llm_model" value="${escapeHtml(data.llm_model)}" /></label>
      <label class="muted">API base URL (OpenAI-compatible or local server)<input name="llm_base_url" value="${escapeHtml(data.llm_base_url)}" /></label>
      <label class="muted">API key ${data.llm_api_key_set ? `(${escapeHtml(data.llm_api_key_preview)})` : "(not set — local reasoner stays available)"}<input name="llm_api_key" type="password" placeholder="leave blank to keep" /></label>
      <label class="muted">Appearance
        <select name="appearance"><option value="command-dark">command dark</option></select>
      </label>
      <label class="muted"><input name="voice_output" type="checkbox" ${state.voiceOutput ? "checked" : ""} /> Auto speak replies</label>
      <label class="muted"><input name="male_voice" type="checkbox" ${state.maleVoice !== false ? "checked" : ""} /> Prefer male voice</label>
      <label class="muted">Voice speed<input name="voice_rate" type="range" min="0.7" max="1.2" step="0.02" value="${escapeHtml(String(state.voiceRate || 0.96))}" /></label>
      <label class="muted">Voice volume<input name="voice_volume" type="range" min="0.2" max="1" step="0.05" value="${escapeHtml(String(state.voiceVolume || 1))}" /></label>
      <label class="muted">Language
        <select name="speech_lang">
          <option value="auto">Match conversation (English / Hindi / Hinglish)</option>
          <option value="en-US">English</option>
          <option value="hi-IN">Hindi</option>
        </select>
      </label>
      <label class="muted"><input name="search_enabled" type="checkbox" ${data.search_enabled ? "checked" : ""} /> Enable web search</label>
      <label class="muted"><input name="developer_mode" type="checkbox" ${state.developer ? "checked" : ""} /> Developer / diagnostics mode</label>
      <label class="muted"><input name="gestures" type="checkbox" ${state.gestures ? "checked" : ""} /> Gesture control (camera)</label>
      <label class="muted"><input name="reduce_motion" type="checkbox" ${data.reduce_motion ? "checked" : ""} /> Reduce motion</label>
      <label class="muted"><input name="local_only" type="checkbox" ${data.local_only ? "checked" : ""} /> Prefer local-first behavior</label>
      <p class="muted">Privacy: API keys stay on this device. Microphone and camera are requested only when you use voice or gestures. Memory is stored locally.</p>
      <button type="submit">Save</button>
    </form>
    <p class="muted">KRYPTON does not impose credits or usage caps. Keys remain on this machine.</p>`;
  document.getElementById("settings-form").onsubmit = async (event) => {
    event.preventDefault();
    const form = event.target;
    if (form.voice_output) {
      state.voiceOutput = form.voice_output.checked;
      localStorage.setItem("krypton.voiceOutput", state.voiceOutput ? "true" : "false");
      updateVoiceButtons();
    }
    if (form.male_voice) {
      state.maleVoice = form.male_voice.checked;
      localStorage.setItem("krypton.maleVoice", state.maleVoice ? "true" : "false");
    }
    if (form.voice_rate) {
      state.voiceRate = Number(form.voice_rate.value);
      localStorage.setItem("krypton.voiceRate", String(state.voiceRate));
    }
    if (form.voice_volume) {
      state.voiceVolume = Number(form.voice_volume.value);
      localStorage.setItem("krypton.voiceVolume", String(state.voiceVolume));
    }
    if (form.developer_mode) {
      state.developer = form.developer_mode.checked;
      state.revealTools = state.developer;
      localStorage.setItem("krypton.developer", state.developer ? "true" : "false");
      document.getElementById("os")?.classList.toggle("developer-on", state.developer);
    }
    if (form.gestures) {
      state.gestures = form.gestures.checked;
      const toggle = document.getElementById("gesture-toggle");
      if (toggle) {
        toggle.checked = state.gestures;
        toggle.dispatchEvent(new Event("change"));
      }
    }
    const payload = {
      llm_model: form.llm_model.value,
      llm_base_url: form.llm_base_url.value,
      llm_provider: form.llm_provider.value,
      search_enabled: form.search_enabled.checked,
      appearance: form.appearance.value,
      reveal_tool_details: !!state.developer,
      reduce_motion: form.reduce_motion.checked,
      local_only: form.local_only.checked,
    };
    if (form.llm_api_key.value.trim()) payload.llm_api_key = form.llm_api_key.value.trim();
    await api("/api/settings", { method: "PUT", body: JSON.stringify(payload) });
    await loadHealth();
    renderSettings();
  };
}

document.getElementById("new-session").onclick = startNewSession;
document.getElementById("refresh-memory").onclick = () => loadMemory();
document.getElementById("close-rail").onclick = closeRail;
els.menu.onclick = () => setRailOpen(!els.rail.classList.contains("open"));
els.backdrop.onclick = closeRail;
document.getElementById("dock-more").onclick = () => setRailOpen(true);
document.getElementById("inspector-toggle").onclick = () => document.querySelector(".os").classList.toggle("show-inspector");
document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeRail(); }, true);
document.querySelectorAll(".nav-btn, .dock button[data-view]").forEach((btn) => {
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
  const category = document.getElementById("memory-category").value.trim() || "general";
  const scope = (document.getElementById("memory-scope") && document.getElementById("memory-scope").value) || "user";
  if (!key || !value) return;
  await api("/api/memory", { method: "POST", body: JSON.stringify({ key, value, category, scope }) });
  document.getElementById("memory-key").value = "";
  document.getElementById("memory-value").value = "";
  await loadMemory();
};
document.getElementById("memory-search").onsubmit = async (event) => {
  event.preventDefault();
  const query = document.getElementById("memory-query").value.trim();
  const scope = (document.getElementById("memory-scope-filter") && document.getElementById("memory-scope-filter").value) || "";
  await loadMemory(query, scope);
};
els.composer.onsubmit = async (event) => {
  event.preventDefault();
  await sendMessage(els.prompt.value);
};
els.prompt.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    els.composer.requestSubmit();
  }
});
setInterval(() => {
  els.clock.textContent = new Date().toISOString().replace("T", " ").slice(0, 19) + "Z";
}, 1000);

function updateVoiceButtons() {
  if (els.voiceOutputBtn) {
    els.voiceOutputBtn.textContent = state.voiceOutput ? "🔊" : "🔇";
    els.voiceOutputBtn.classList.toggle("active", state.voiceOutput);
    els.voiceOutputBtn.title = state.voiceOutput ? "Voice output active (click to mute)" : "Voice output muted (click to enable)";
  }
}

function toggleVoiceInput(targetInputEl) {
  state.voiceTarget = targetInputEl || document.getElementById("omni-input") || els.prompt;
  if (state.voicePaused && state.voiceMode) {
    state.voicePaused = false;
    state.silenceRetries = 0;
    setVoiceChrome();
    if (nativeVoiceActive()) NativeVoice.setVoiceMode(true);
    startVoiceListen();
    return;
  }
  if (state.voiceMode) {
    stopVoiceMode();
    return;
  }
  state.voiceMode = true;
  state.voicePaused = false;
  state.voiceOutput = true;
  state.nativeVoice = NativeVoice.available();
  localStorage.setItem("krypton.voiceOutput", "true");
  state.silenceRetries = 0;
  updateVoiceButtons();
  setVoiceChrome();
  if (state.speaking) {
    if (state.nativeVoice) NativeVoice.stopSpeaking();
    else VoiceProvider.stopSpeaking();
  }
  if (state.nativeVoice) {
    NativeVoice.setVoiceMode(true);
  } else {
    startVoiceListen();
  }
}

if (els.voiceInputBtn) {
  els.voiceInputBtn.onclick = () => toggleVoiceInput(document.getElementById("omni-input"));
}
if (els.chatVoiceBtn) {
  els.chatVoiceBtn.onclick = () => toggleVoiceInput(els.prompt);
}
if (els.voiceOutputBtn) {
  els.voiceOutputBtn.onclick = () => {
    state.voiceOutput = !state.voiceOutput;
    localStorage.setItem("krypton.voiceOutput", state.voiceOutput ? "true" : "false");
    updateVoiceButtons();
    if (!state.voiceOutput) {
      VoiceProvider.stopSpeaking();
    }
  };
}

async function renderVitals() {
  const rail = document.getElementById("vitals");
  if (!rail) return;
  let status = {};
  try {
    status = await api("/api/status");
  } catch (_error) {
    status = {};
  }
  const v = status.vitals || {};
  const battery = v.battery;
  const memory = v.memory;
  const cpu = v.cpu;
  const network = v.network || "—";
  const ai = v.ai || (status.mode === "llm" ? "Connected" : "Local");
  const cards = [
    { k: "BATTERY", val: battery != null && battery !== "" ? `${battery}%` : "—", meter: Number(battery) },
    { k: "NETWORK", val: network },
    { k: "DEVICE", val: v.device || "Android" },
    { k: "MEMORY", val: memory != null && memory !== "" ? `${memory}%` : "Available", meter: Number(memory) },
    { k: "CPU", val: cpu != null && cpu !== "" ? `${cpu}%` : "Online", meter: Number(cpu) },
    { k: "AI", val: ai },
  ];
  rail.innerHTML = cards.map((c) => `
    <article class="vital">
      <span>${c.k}</span>
      <b>${escapeHtml(String(c.val))}</b>
      ${Number.isFinite(c.meter) ? `<div class="progress"><span style="width:${Math.max(4, Math.min(100, c.meter))}%"></span></div>` : ""}
    </article>
  `).join("");
}

async function renderDeveloper() {
  const root = document.getElementById("view-developer");
  if (!root) return;
  const drawer = document.getElementById("developer-drawer");
  if (drawer) drawer.hidden = !state.developer;
  document.getElementById("os")?.classList.toggle("developer-on", !!state.developer);
  await renderSystems();
  const systems = document.getElementById("view-systems");
  root.innerHTML = `
    <div class="panel-head"><h2>Developer / Diagnostics</h2><span class="muted">Intent, plan, tools, risk, logs</span></div>
    <p class="muted">This panel is hidden from the normal AI conversation. Operator traces stay here.</p>
    <div id="developer-log" class="panel"></div>
  `;
  const log = document.getElementById("developer-log");
  if (systems && log) log.innerHTML = systems.innerHTML;
}

function renderAttachTray() {
  const tray = document.getElementById("attach-tray");
  if (!tray) return;
  if (!state.attachments.length) {
    tray.hidden = true;
    tray.innerHTML = "";
    return;
  }
  tray.hidden = false;
  tray.innerHTML = state.attachments.map((item, index) => `
    <span class="attach-chip">${escapeHtml(item.name || "file")}
      <button type="button" data-drop-attach="${index}" aria-label="Remove">×</button>
    </span>
  `).join("");
  tray.querySelectorAll("[data-drop-attach]").forEach((button) => {
    button.onclick = () => {
      state.attachments.splice(Number(button.dataset.dropAttach), 1);
      renderAttachTray();
    };
  });
}

function bindStudioToolbar() {
  document.querySelectorAll("[data-studio]").forEach((button) => {
    button.onclick = async () => {
      const action = button.dataset.studio;
      const api3d = window.KryptonSignal;
      if (action === "clear") {
        if (!window.confirm("Clear the 3D scene?")) return;
        try {
          await api("/api/scene/clear", { method: "POST", body: "{}" });
        } catch (_error) {
          await sendMessage("Clear the 3D scene.");
        }
        if (api3d) api3d.reload();
        return;
      }
      if (!api3d) return;
      if (action === "reset") api3d.resetCamera?.();
      if (action === "fit") api3d.fitObject?.();
      if (action === "zoom-in" || action === "zoom") api3d.zoom?.(-0.35);
      if (action === "zoom-out") api3d.zoom?.(0.35);
      if (action === "orbit") api3d.orbit?.(0.35, 0);
      if (action === "pan") api3d.pan?.(0.2, 0);
    };
  });
  const gesture = document.getElementById("gesture-toggle");
  if (gesture) {
    gesture.onchange = async () => {
      state.gestures = gesture.checked;
      if (!gesture.checked) {
        toastSafe("Touch orbit, pinch zoom, and the toolbar remain available.");
        return;
      }
      try {
        if (!navigator.mediaDevices?.getUserMedia) {
          throw new Error("Camera APIs are not available on this device.");
        }
        const stream = await navigator.mediaDevices.getUserMedia({ video: true });
        stream.getTracks().forEach((track) => track.stop());
        toastSafe("Camera allowed. Hand tracking is not installed on this build — use touch orbit, pinch zoom, and the toolbar.");
      } catch (error) {
        gesture.checked = false;
        state.gestures = false;
        toastSafe(error.message || "Camera permission denied. Touch controls remain available.");
      }
    };
  }
}

function hideStartup() {
  const overlay = document.getElementById("startup");
  if (!overlay) return;
  window.setTimeout(() => overlay.classList.add("done"), 2100);
}

function toastSafe(message) {
  const text = String(message || "").trim();
  if (!text) return;
  addMessage("assistant", text, [], "info");
}

function bindComposerExtras() {
  document.getElementById("attach-btn")?.addEventListener("click", () => {
    document.getElementById("file-input")?.click();
  });
  document.getElementById("file-input")?.addEventListener("change", async (event) => {
    const files = Array.from(event.target.files || []);
    for (const file of files) {
      state.attachments.push(await fileToPayload(file));
    }
    renderAttachTray();
    event.target.value = "";
  });
  document.getElementById("exit-confirm")?.addEventListener("click", () => {
    if (window.KryptonAndroid && window.KryptonAndroid.exit) window.KryptonAndroid.exit();
  });
  window.KryptonHost = {
    filesPicked(payload) {
      try {
        const items = typeof payload === "string" ? JSON.parse(payload) : payload;
        (items || []).forEach((item) => state.attachments.push(item));
        renderAttachTray();
      } catch (_error) { /* ignore malformed native payload */ }
    },
    requestExit() {
      const dialog = document.getElementById("exit-dialog");
      if (dialog && dialog.showModal) dialog.showModal();
    },
  };
  document.addEventListener("keydown", (event) => {
    if (event.key === "/" && document.activeElement !== els.prompt && document.activeElement?.tagName !== "TEXTAREA" && document.activeElement?.tagName !== "INPUT") {
      event.preventDefault();
      els.prompt?.focus();
    }
  });
}

async function fileToPayload(file) {
  const buffer = await file.arrayBuffer();
  const bytes = new Uint8Array(buffer);
  let binary = "";
  bytes.forEach((b) => { binary += String.fromCharCode(b); });
  return { name: file.name, mime: file.type, data: btoa(binary) };
}

function previewActiveFile(content) {
  const file = content != null ? { path: state.filePath, content } : { path: state.filePath, content: state.buffers[state.filePath] };
  const frame = document.getElementById("live-preview");
  if (!frame) return;
  if (!/\.html?$/i.test(file.path || "")) {
    toastSafe("Live preview is for HTML files. Open index.html from the project.");
    return;
  }
  frame.srcdoc = file.content || "";
}

async function readPulseArticle(item) {
  setAvatarState("thinking");
  try {
    const payload = await api("/api/news/read", {
      method: "POST",
      body: JSON.stringify({ url: item.url, title: item.title, source: item.source }),
    });
    const spoken = payload.summary || payload.spoken || payload.error || "I could not read that article.";
    addMessage("assistant", spoken);
    speakAssistantReply(spoken);
    if (!state.voiceOutput) setAvatarState("idle");
  } catch (error) {
    setAvatarState("error");
    addMessage("assistant", error.message || "Article could not be read.", [], "error");
  }
}

async function boot() {
  hideStartup();
  updateVoiceButtons();
  bindScenePicker();
  bindComposerExtras();
  bindStudioToolbar();
  document.getElementById("os")?.classList.toggle("developer-on", !!state.developer);
  const inspect = document.getElementById("inspector-toggle");
  if (inspect) inspect.hidden = !state.developer;
  await loadHealth();
  const settings = await api("/api/settings").catch(() => ({}));
  state.revealTools = !!state.developer;
  state.reduceMotion = !!settings.reduce_motion;
  document.body.classList.toggle("reduce-motion", state.reduceMotion);
  await restoreSession();
  await loadSessions();
  await loadMemory();
  await loadActivity();
  await loadRunHistory();
  const hash = location.hash.replace(/^#/, "");
  if (!hash) history.replaceState(null, "", "#chat");
  setView(TITLES[hash] ? hash : (state.view === "command" ? "chat" : state.view));
}

window.addEventListener("hashchange", () => {
  const name = location.hash.replace(/^#/, "");
  if (name && name !== state.view) setView(name, true);
});

boot();
setInterval(loadHealth, 20000);
