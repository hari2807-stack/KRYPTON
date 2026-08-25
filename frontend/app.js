const state = {
  sessionId: localStorage.getItem("krypton.sessionId") || null,
  sending: false,
  view: localStorage.getItem("krypton.view") === "command" ? "chat" : (localStorage.getItem("krypton.view") || "chat"),
  filePath: "main.py",
  tabs: ["main.py"],
  dirty: {},
  buffers: {},
  revealTools: localStorage.getItem("krypton.developer") === "true",
  reduceMotion: false,
  voiceOutput: localStorage.getItem("krypton.voiceOutput") === "true",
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
  developer: localStorage.getItem("krypton.developer") === "true",
  attachment: null,
  thinkingTimer: null,
  streamAbort: null,
  sendToken: 0,
  handOn: false,
  effectsOn: false,
  voiceLanguage: "auto",
  cameraStream: null,
  cameraFacing: "user",
  systemDismissed: localStorage.getItem("krypton.systemCard") === "off",
  lastAssistantText: "",
  cloudState: "NOT_CONFIGURED",
  codingStatus: "",
  codeRunToken: 0,
  codingRunSettled: false,
  submitLock: false,
  draftMessage: "",
  networkPhase: "CONNECTING",
  uiPhase: "READY",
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
  voiceOutToggle: document.getElementById("voice-output-toggle"),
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
    rec.lang = state.voiceLanguage === "hi" ? "hi-IN" : "en-US";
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
    utterance.rate = 0.96;
    utterance.pitch = 0.85;
    pickMaleVoice(utterance, clean);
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
  speakForced(text) {
    if (this.bridge && this.bridge.speakForced) this.bridge.speakForced(text || "");
    else if (this.bridge && this.bridge.speak) this.bridge.speak(text || "");
  },
  stopSpeaking() {
    if (this.bridge && this.bridge.stopSpeaking) this.bridge.stopSpeaking();
  },
  setTtsEnabled(on) {
    if (this.bridge && this.bridge.setTtsEnabled) this.bridge.setTtsEnabled(!!on);
  },
  setVoiceMode(on) {
    if (this.bridge && this.bridge.setVoiceMode) this.bridge.setVoiceMode(!!on);
  },
  pause() {
    if (this.bridge && this.bridge.pause) this.bridge.pause();
  },
  setLanguage(code) {
    if (this.bridge && this.bridge.setLanguage) this.bridge.setLanguage(code || "auto");
  },
};

function pickMaleVoice(utterance, text) {
  if (!window.speechSynthesis) return;
  const voices = window.speechSynthesis.getVoices() || [];
  const hindi = /[\u0900-\u097F]/.test(text) || /\b(hai|kya|namaste|kaise|bhai)\b/i.test(text);
  const lang = hindi ? "hi" : "en";
  const scored = voices
    .map((voice) => {
      let score = 0;
      const name = `${voice.name} ${voice.lang} ${voice.voiceURI || ""}`.toLowerCase();
      if (voice.lang.toLowerCase().startsWith(lang)) score += 4;
      if (/male|david|daniel|mark|ravi|thomas|tpd|iol|rbc|fis|hid|hmd/.test(name)) score += 8;
      if (/en-us-x-tpd|en-gb-x-rbc|en-us-x-iol/.test(name)) score += 10;
      if (/female|woman|zira|samantha|sfg|tpf|cfn|en-us-x-sfg/.test(name)) score -= 12;
      if (voice.localService) score += 2;
      return { voice, score };
    })
    .sort((a, b) => b.score - a.score);
  if (scored[0]) utterance.voice = scored[0].voice;
  utterance.lang = hindi ? "hi-IN" : "en-US";
}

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
      if (state.speaking && !state.sending) {
        state.speaking = false;
      }
      if (!state.speaking && !state.sending) setAvatarState("idle");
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
  setAvatarState("thinking");
  submitMessage(spoken, source || "voice");
}

function jarvisSpeakText(reply) {
  let text = String(reply || "")
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/https?:\/\/\S+/g, "")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/^\s*[-*•]\s+/gm, "")
    .replace(/\*\*/g, "")
    .replace(/[-*•#]/g, " ")
    .trim();
  const cut = text.search(/\n(?:UNDERSTOOD:|PLAN:|ACTION:|RESULT:|NEXT:|POLICY:)/);
  if (cut >= 0) text = text.slice(0, cut);
  let spoken = text.replace(/\s+/g, " ").trim();
  if (spoken.length > 800) spoken = spoken.slice(0, 800).replace(/\s+\S*$/, "");
  return spoken;
}

function speakAssistantReply(reply, source) {
  const micTurn = source === "voice" && state.voiceMode;
  if (!state.voiceOutput && !micTurn) {
    setAvatarState(state.sending ? "working" : "idle");
    onVoiceTurnComplete();
    return;
  }
  if (nativeVoiceActive()) {
    state.nativeVoice = true;
    state.speaking = true;
    setAvatarState("speaking");
    const spoken = jarvisSpeakText(reply);
    const hindi = /[\u0900-\u097F]/.test(spoken) || state.voiceLanguage === "hi" || /\b(hai|kya|namaste|kaise|bhai)\b/i.test(spoken);
    NativeVoice.setLanguage(hindi ? "hi-IN" : "en-US");
    if (micTurn && !state.voiceOutput && NativeVoice.speakForced) NativeVoice.speakForced(spoken);
    else NativeVoice.speak(spoken);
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
  if (nativeVoiceActive()) NativeVoice.setTtsEnabled(!!state.voiceOutput);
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
  const stage = document.getElementById("jarvis-avatar-container");
  if (stage) stage.className = `avatar-stage avatar-${st}`;
  if (els.avatarState) els.avatarState.textContent = st === "idle" ? "ready" : st;
  const map = {
    idle: "READY",
    thinking: "WORKING",
    listening: "LISTENING",
    speaking: "SPEAKING",
    working: "WORKING",
    error: "ERROR",
    rate_limited: "RATE LIMITED",
    searching: "SEARCHING",
    generating: "GENERATING",
    building: "BUILDING",
    writing: "WRITING",
    running: "RUNNING",
    reading: "READING",
  };
  setAiChrome(map[st] || (typeof st === "string" && st === st.toUpperCase() ? st : "Ready"));
}

function canonicalUiPhase(label) {
  if (state.listening) return "LISTENING";
  if (state.speaking) return "SPEAKING";
  if (state.sending) return "WORKING";
  const text = String(label || state.uiPhase || "READY").toUpperCase().replace(/_/g, " ");
  if (text === "LISTENING") return "LISTENING";
  if (text === "SPEAKING") return "SPEAKING";
  if (["WORKING", "SEARCHING", "GENERATING", "BUILDING", "WRITING", "RUNNING", "READING", "PREVIEW", "OPENING", "CALCULATING"].includes(text)) {
    return text === "WORKING" ? "WORKING" : text;
  }
  if (text === "TIMEOUT") return "TIMEOUT";
  if (text === "RATE LIMITED" || text === "RATELIMITED") return "RATE LIMITED";
  if (text === "CANCELLED") return "READY";
  if (text === "ERROR") return "ERROR";
  if (state.cloudState === "RATE_LIMITED") return "RATE LIMITED";
  return "READY";
}

function setAiChrome(label) {
  const listen = document.getElementById("state-listening");
  const ready = document.getElementById("state-ready");
  const working = document.getElementById("state-working") || document.getElementById("state-thinking");
  const speak = document.getElementById("state-speaking");
  const error = document.getElementById("state-error");
  const limited = document.getElementById("state-rate-limited");
  const detail = document.getElementById("state-detail");
  const phase = canonicalUiPhase(label);
  state.uiPhase = phase;
  [listen, ready, working, speak, error, limited].forEach((el) => el && el.classList.remove("active"));
  if (error) error.textContent = phase === "TIMEOUT" ? "TIMEOUT" : "ERROR";
  if (working) working.textContent = phase === "WORKING" ? "WORKING" : (["SEARCHING", "GENERATING", "BUILDING", "WRITING", "RUNNING", "READING", "PREVIEW", "OPENING", "CALCULATING"].includes(phase) ? phase : "WORKING");
  if (detail) detail.textContent = phase;
  if (phase === "LISTENING" && listen) { listen.classList.add("active"); return; }
  if (phase === "SPEAKING" && speak) { speak.classList.add("active"); return; }
  if (phase === "RATE LIMITED" && limited) { limited.classList.add("active"); return; }
  if ((phase === "ERROR" || phase === "TIMEOUT") && error) {
    error.classList.add("active");
    return;
  }
  if (phase !== "READY" && working) {
    working.classList.add("active");
    return;
  }
  if (ready) ready.classList.add("active");
}

const TITLES = {
  chat: "Chat",
  workspace: "Files",
  code: "Coding Studio",
  signal: "3D Studio",
  pulse: "Web",
  memory: "Memory",
  systems: "System",
  settings: "Settings",
  command: "Chat",
  plans: "Plans",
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

function classifyNetworkError(error, status) {
  const text = String((error && error.message) || error || "");
  if (!navigator.onLine) return "OFFLINE";
  if (status === 429 || /429|quota|rate limit/i.test(text)) return "RATE_LIMITED";
  if (status === 401 || status === 403 || /auth/i.test(text)) return "AUTH_ERROR";
  if (error && (error.code === "TIMEOUT" || /TIMEOUT/i.test(text))) return "TIMEOUT";
  if (status >= 500) return "SERVER_ERROR";
  return "SERVER_ERROR";
}

async function api(path, options = {}) {
  try {
    const response = await fetch(path, {
      cache: "no-store",
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await response.json().catch(() => ({}));
    if (response.status === 429) {
      state.networkPhase = "RATE_LIMITED";
      state.cloudState = "RATE_LIMITED";
    } else if (response.ok && state.networkPhase === "OFFLINE") {
      state.networkPhase = "CONNECTED";
    } else if (response.ok && state.networkPhase === "CONNECTING") {
      state.networkPhase = navigator.onLine ? "CONNECTED" : "OFFLINE";
    }
    if (!response.ok) {
      state.networkPhase = classifyNetworkError(data.detail || data.message, response.status);
      throw new Error(errorMessage(data, response.statusText || "Request failed"));
    }
    return data;
  } catch (error) {
    if (error && error.message && /Request failed|detail/i.test(error.message) && state.networkPhase) throw error;
    if (!navigator.onLine) state.networkPhase = "OFFLINE";
    else if (error && (error.name === "AbortError" || error.code === "TIMEOUT")) state.networkPhase = error.code === "TIMEOUT" ? "TIMEOUT" : state.networkPhase;
    throw error;
  }
}

const KryptonApiClient = {
  request: api,
  phase() {
    return state.networkPhase || "CONNECTING";
  },
};
window.KryptonApiClient = KryptonApiClient;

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
  if (name === "command" || name === "plans") name = "chat";
  if (!TITLES[name]) name = "chat";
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
  document.body.dataset.view = name;
  const widget = document.getElementById("system-widget");
  if (widget) widget.hidden = true;
  closeRail();
  if (name !== "signal" && state.handOn) {
    toggleHandControl();
  }
  const loaders = {
    command: renderCommand,
    workspace: renderWorkspace,
    code: renderCode,
    pulse: renderPulse,
    plans: renderPlans,
    systems: renderSystems,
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
      <h3>Hello, I'm Krypton.</h3>
      <p>How can I help you today?</p>
      <div id="chat-suggestions" class="suggestions"></div>
    </div>`;
  loadSuggestionButtons(document.getElementById("chat-suggestions"));
}

function addMessage(role, content, toolCalls, extraClass) {
  const text = String(content || "");
  if (role === "assistant" && text && text === state.lastAssistantText) {
    return { wrap: els.log.querySelector(".msg.assistant:last-of-type"), body: els.log.querySelector(".msg.assistant:last-of-type .body") };
  }
  if (role === "assistant") state.lastAssistantText = text;
  const empty = els.log.querySelector(".empty");
  if (empty) empty.remove();
  const div = document.createElement("article");
  div.className = `msg ${role}${extraClass ? ` ${extraClass}` : ""}`;
  const who = document.createElement("div");
  who.className = "who";
  who.textContent = role === "user" ? "You" : role === "tool" ? "Tool" : "KRYPTON";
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
    if (state.developer && state.revealTools) {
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
    get_news: "SEARCHING",
    web_search: "SEARCHING",
    list_workspace: "READING",
    list_files: "READING",
    read_file: "READING",
    write_file: "WRITING",
    create_file: "WRITING",
    edit_file: "WRITING",
    delete_file: "Deleting file",
    display_3d_object: "GENERATING",
    edit_3d_scene: "GENERATING",
    search_3d_asset: "SEARCHING",
    import_3d_asset: "GENERATING",
    run_scene_code: "GENERATING",
    scaffold_project: "BUILDING",
    create_project: "BUILDING",
    build_project: "BUILDING",
    run_python: "RUNNING",
    run_code: "RUNNING",
    run_command: "RUNNING",
    test_project: "RUNNING",
    preview_project: "PREVIEW",
    read_webpage: "READING",
    read_article: "READING",
    analyze_file: "READING",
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

function addThinkingBubble(label) {
  removeThinkingBubble();
  const empty = els.log.querySelector(".empty");
  if (empty) empty.remove();
  const div = document.createElement("article");
  div.className = "msg assistant thinking-msg";
  div.id = "thinking-bubble";
  const status = label || "Working";
  div.innerHTML = `<div class="who">KRYPTON</div><div class="body thinking-dots">${escapeHtml(status)} <span></span><span></span><span></span></div>`;
  els.log.appendChild(div);
  els.log.scrollTop = els.log.scrollHeight;
}

function setThinkingLabel(label) {
  const el = document.getElementById("thinking-bubble");
  if (!el) return;
  const body = el.querySelector(".body");
  if (body) body.innerHTML = `${escapeHtml(label || "Working")} <span></span><span></span><span></span>`;
}

function removeThinkingBubble() {
  const el = document.getElementById("thinking-bubble");
  if (el) el.remove();
}

function createLiveTimeline() {
  const empty = els.log.querySelector(".empty");
  if (empty) empty.remove();
  const div = document.createElement("article");
  div.className = "msg execution live-timeline" + (state.developer ? "" : " user-approval");
  div.hidden = !state.developer;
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
      div.hidden = false;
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
        const label = event.message || event.activity || "WORKING";
        setThinkingLabel(label);
        setAiChrome(label);
        live.upsert({ key: "think", label, state: "active", event });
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
        const label = event.activity || event.message || toolLabel(event.tool);
        setThinkingLabel(label);
        setAiChrome(label);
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
  if (state.streamAbort) {
    try { state.streamAbort.abort("superseded"); } catch (_err) {}
  }
  const abort = new AbortController();
  abort._kryptonReason = "timeout";
  state.streamAbort = abort;
  const timer = setTimeout(() => {
    try { abort.abort("timeout"); } catch (_err) {}
  }, 28000);
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify(payload),
      signal: abort.signal,
    });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(errorMessage(data, response.statusText || "Stream failed"));
    }
    let result = null;
    let first = true;
    await readSSE(response, (event) => {
      if (event.session_id) {
        state.sessionId = event.session_id;
        localStorage.setItem("krypton.sessionId", state.sessionId);
        if (payload && !payload.session_id) payload.session_id = event.session_id;
      }
      if (event.session && event.session.id) {
        state.sessionId = event.session.id;
        localStorage.setItem("krypton.sessionId", state.sessionId);
        if (payload) payload.session_id = event.session.id;
      }
      if (first) {
        first = false;
        removeThinkingBubble();
      }
      if (event.type === "thinking" || event.type === "processing") {
        setThinkingLabel(event.message || "Working");
      }
      if (state.developer || event.type === "approval_required") live.applyEvent(event);
      else if (event.type === "error" && state.developer) live.applyEvent(event);
      if (event.type === "result" || event.type === "stream_end") {
        if (event.type === "result") result = event;
      }
    });
    if (!result) throw new Error("The assistant did not finish responding.");
    return result;
  } catch (error) {
    if (error && (error.name === "AbortError" || /aborted/i.test(String(error.message || "")))) {
      const reason = String(abort._kryptonReason || abort.reason || (error.cause && error.cause.message) || error.message || "");
      if (/superseded/i.test(reason) || (abort.reason && String(abort.reason) === "superseded")) {
        const skip = new Error("SUPERSEDED");
        skip.code = "SUPERSEDED";
        throw skip;
      }
      if (/cancel/i.test(reason)) {
        const cancelled = new Error("CANCELLED");
        cancelled.code = "CANCELLED";
        throw cancelled;
      }
      const timeoutErr = new Error("TIMEOUT");
      timeoutErr.code = "TIMEOUT";
      throw timeoutErr;
    }
    throw error;
  } finally {
    clearTimeout(timer);
    if (state.streamAbort === abort) state.streamAbort = null;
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
  els.send.disabled = sending;
  els.send.textContent = sending ? "…" : "Send";
  els.composer.setAttribute("aria-busy", sending ? "true" : "false");
  if (els.prompt) els.prompt.disabled = false;
  if (state.thinkingTimer) {
    clearTimeout(state.thinkingTimer);
    state.thinkingTimer = null;
  }
  if (sending) {
    state.sendToken = (state.sendToken || 0) + 1;
    const token = state.sendToken;
    state.thinkingTimer = setTimeout(() => {
      if (state.sendToken !== token || !state.sending) return;
      if (state.streamAbort) {
        try { state.streamAbort.abort(); } catch (_err) {}
      }
    }, 48000);
  } else if (state.avatarState === "thinking" || state.avatarState === "working") {
    setAvatarState("idle");
  }
}

async function loadHealth() {
  try {
    const health = await api("/health");
    els.health.textContent = "connecting";
    const diagnostics = await api("/api/diagnostics").catch(() => null);
    const cloudState = health.cloud_state || "NOT_CONFIGURED";
    const llmDegraded = !!(diagnostics && diagnostics.subsystems && diagnostics.subsystems.llm && diagnostics.subsystems.llm.status && diagnostics.subsystems.llm.status !== "healthy");
    state.cloudState = llmDegraded && cloudState === "CONNECTED" ? "DEGRADED" : cloudState;
    const labels = {
      NOT_CONFIGURED: "Local",
      CONNECTING: "Connecting",
      CONNECTED: "Cloud",
      DEGRADED: "Cloud · degraded",
      FAILED: "Failed",
      LOCAL_MODE: "Local",
      RATE_LIMITED: "Rate limited",
      AUTH_ERROR: "Auth error",
      MODEL_ERROR: "Model error",
      NETWORK_ERROR: "Network error",
    };
    const warnStates = { DEGRADED: 1, FAILED: 1, RATE_LIMITED: 1, AUTH_ERROR: 1, MODEL_ERROR: 1, NETWORK_ERROR: 1 };
    els.health.textContent = labels[state.cloudState] || "Local";
    els.health.className = state.cloudState === "CONNECTED" ? "dot ok" : (warnStates[state.cloudState] ? "dot warn" : "dot");
    els.mode.textContent = "AI Assistant";
    const model = document.getElementById("model-name");
    const aiStatus = document.getElementById("ai-status");
    const sysAi = document.getElementById("sys-ai");
    if (model) model.textContent = state.cloudState === "CONNECTED" ? (health.model || "CLOUD CORE") : "KRYPTON CORE";
    if (aiStatus) {
      const statusText = {
        NOT_CONFIGURED: "LOCAL",
        CONNECTING: "CONNECTING",
        CONNECTED: "CONNECTED",
        DEGRADED: "DEGRADED",
        FAILED: "FAILED",
        LOCAL_MODE: "LOCAL",
        RATE_LIMITED: "RATE LIMITED",
        AUTH_ERROR: "AUTH ERROR",
        MODEL_ERROR: "MODEL ERROR",
        NETWORK_ERROR: "NETWORK ERROR",
      }[state.cloudState] || "LOCAL";
      aiStatus.textContent = statusText;
      aiStatus.style.color = state.cloudState === "CONNECTED" ? "#4fd2ff" : (state.cloudState === "LOCAL_MODE" || state.cloudState === "NOT_CONFIGURED" ? "#3ee0a0" : "#ffb347");
    }
    if (sysAi) sysAi.textContent = labels[state.cloudState] || "";
    setCloudBanner(state.cloudState !== "NOT_CONFIGURED");
    if (state.sending) setAiChrome("WORKING");
    else if (state.listening) setAiChrome("LISTENING");
    else if (state.speaking) setAiChrome("SPEAKING");
    else if (state.cloudState === "RATE_LIMITED") setAiChrome("RATE LIMITED");
    else setAiChrome((document.getElementById("jarvis-avatar-state") || {}).textContent === "ready" ? "READY" : (state.avatarState || "READY").toUpperCase());
    if (state.cloudState === "CONNECTED") showApiSetup(false);
    updateSystemWidget();
    els.tools.innerHTML = "";
    els.toolStatus.innerHTML = "";
    health.tools.forEach((name) => {
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.textContent = name;
      els.tools.appendChild(chip);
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
    const sessions = data.sessions || [];
    const hasLocalChat = !!(els.log && els.log.querySelector(".msg.user"));
    if (!sessions.length && hasLocalChat) {
      els.sessions.innerHTML = "";
      const item = document.createElement("div");
      item.className = "session-item active";
      const label = document.createElement("span");
      label.textContent = "Current chat";
      item.appendChild(label);
      item.onclick = () => setView("chat");
      els.sessions.appendChild(item);
      return;
    }
    els.sessions.innerHTML = sessions.length ? "" : '<div class="fact">No conversations yet.</div>';
    sessions.forEach((session) => {
      const item = document.createElement("div");
      item.className = "session-item" + (session.id === state.sessionId ? " active" : "");
      const label = document.createElement("span");
      label.textContent = session.title;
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
      item.append(label, remove);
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
  state.lastAssistantText = "";
  localStorage.removeItem("krypton.sessionId");
  setView("chat");
  els.title.textContent = TITLES.chat;
  els.context.textContent = "New console";
  renderEmpty();
  await loadSessions();
  els.prompt.focus();
}

function draftFields() {
  return [els.prompt, document.getElementById("omni-input"), document.getElementById("code-ask"), document.getElementById("scene-command-input")].filter(Boolean);
}

function readActiveDraft() {
  const prompt = els.prompt && els.prompt.value;
  if (prompt && String(prompt).trim()) return String(prompt).trim();
  for (const field of draftFields()) {
    if (field && String(field.value || "").trim()) return String(field.value).trim();
  }
  return "";
}

function clearDrafts() {
  state.draftMessage = "";
  draftFields().forEach((field) => {
    field.value = "";
  });
}

function submitMessage(raw, source = "typed") {
  const message = raw == null || raw === "" ? readActiveDraft() : String(raw);
  return sendMessage(message, source);
}

function isRateLimitError(error) {
  const text = String((error && error.message) || error || "");
  return /429|quota|rate limit/i.test(text);
}

async function sendMessage(raw, source = "typed") {
  const message = (raw || "").trim();
  if (!message || state.sending || state.submitLock) return;
  state.submitLock = true;
  state.draftMessage = message;
  clearDrafts();
  if (/\b(camera on|open camera|start camera|camera on karo|camera chalu|camera kholo|camera chalu karo)\b/i.test(message)) {
    addMessage("user", message);
    startCamera();
    addMessage("assistant", "Camera is on. Capture a photo when you are ready.");
    state.submitLock = false;
    return;
  }
  setView("chat");
  setSending(true);
  const token = state.sendToken;
  setAvatarState(source === "voice" ? "thinking" : "working");
  if (nativeVoiceActive()) NativeVoice.stopSpeaking();
  VoiceProvider.stopSpeaking();
  state.speaking = false;
  addMessage("user", message);
  addThinkingBubble("Working");
  const live = createLiveTimeline();
  const payload = { message, session_id: state.sessionId, source };
  if (state.attachment && state.attachment.path) {
    payload.attachment_path = state.attachment.path;
    payload.attachment_id = state.attachment.attachment_id || state.attachment.path;
    if (!/\b(this|file|photo|image|picture|attach)/i.test(message)) {
      payload.message = `${message}\n\n[Attached ${state.attachment.filename || state.attachment.path}]`;
    }
  }
  try {
    let data = null;
    try {
      data = await streamRequest("/api/chat/stream", payload, live);
    } catch (_error) {
      if (state.sendToken !== token) return;
      if (_error && _error.code === "SUPERSEDED") return;
      if (_error && (_error.code === "TIMEOUT" || _error.code === "CANCELLED" || _error.code === "ABORTED")) throw _error;
      payload.session_id = state.sessionId || payload.session_id;
      const fallbackAbort = new AbortController();
      const fallbackTimer = setTimeout(() => fallbackAbort.abort(), 12000);
      try {
        data = await api("/api/chat", {
          method: "POST",
          body: JSON.stringify(payload),
          signal: fallbackAbort.signal,
        });
      } finally {
        clearTimeout(fallbackTimer);
      }
      hydrateTimelineFromExecution(live, data.execution);
    }
    if (state.sendToken !== token) return;
    if (!data) throw new Error("No execution result");
    state.sessionId = data.session.id;
    localStorage.setItem("krypton.sessionId", state.sessionId);
    if (data.tool_calls && data.tool_calls.length && state.developer) {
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
    removeThinkingBubble();
    const reply = data.reply || "";
    if (reply) {
      const shown = addMessage("assistant", reply, data.tool_calls || []);
      if (shown && shown.body) shown.body.textContent = reply;
    }
    els.title.textContent = data.session.title;
    els.context.textContent = `Session · ${data.session.title}`;

    if ((state.voiceOutput || (source === "voice" && state.voiceMode)) && data.reply) {
      speakAssistantReply(data.reply, source);
    } else {
      onVoiceTurnComplete();
    }

    Promise.allSettled([
      loadMemory(),
      loadActivity(),
      loadRunHistory(),
      loadOperatorPresence(),
      loadApprovalQueue(),
      loadJobs(),
    ]);
    if (window.KryptonSignal) window.KryptonSignal.reload();
    const usedScene = (data.tool_calls || []).some((call) => isSceneTool(call.name) && call.ok !== false);
    if (usedScene) {
      setView("signal");
      await refreshScene(true);
    }
    const usedCode = (data.tool_calls || []).some((call) => ["write_file", "scaffold_project", "run_python"].includes(call.name) && call.ok !== false);
    if (usedCode) {
      const created = (data.tool_calls || []).find((call) => call.name === "scaffold_project" && call.ok !== false);
      const written = (data.tool_calls || []).find((call) => call.name === "write_file" && call.ok !== false);
      const entry = (created && created.result && (created.result.entry || (created.result.written || [])[0]))
        || (written && written.result && written.result.path);
      if (entry && isCodePath(entry)) {
        state.filePath = entry;
        if (!state.tabs.includes(entry)) state.tabs.push(entry);
      }
      setView("code");
    }
    const usedWeb = (data.tool_calls || []).some((call) => ["web_search", "get_news", "read_webpage", "read_article"].includes(call.name) && call.ok !== false);
    if (usedWeb && state.view === "pulse") renderPulse();
  } catch (error) {
    if (state.sendToken !== token) return;
    if (error && error.code === "SUPERSEDED") return;
    state.speaking = false;
    if (nativeVoiceActive()) NativeVoice.stopSpeaking();
    VoiceProvider.stopSpeaking();
    const rateLimited = isRateLimitError(error);
    if (rateLimited) {
      state.cloudState = "RATE_LIMITED";
      state.networkPhase = "RATE_LIMITED";
      setAvatarState("rate_limited");
    } else {
      setAvatarState("error");
    }
    const timedOut = error && (error.code === "TIMEOUT" || String(error.message || "") === "TIMEOUT");
    const cancelled = error && (error.code === "CANCELLED" || error.code === "ABORTED" || /aborted/i.test(String(error.message || "")));
    const text = timedOut
      ? "That request timed out. I stopped waiting so KRYPTON would not stay in WORKING."
      : cancelled
        ? "That request was cancelled before it finished."
        : rateLimited
          ? "Gemini is rate limited. I stopped retrying so KRYPTON would not keep spinning."
          : friendlyClientError(error.message);
    addMessage("assistant", text, [], timedOut || cancelled || rateLimited ? "info" : "error");
    if (state.voiceMode) scheduleListen(700);
    else onVoiceTurnComplete();
  } finally {
    state.submitLock = false;
    if (state.sendToken === token) {
      removeThinkingBubble();
      setSending(false);
      try { await loadSessions(); } catch (_err) {}
      try { await loadHealth(); } catch (_err) {}
      els.prompt.focus();
    }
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
  const listing = await api("/api/workspace/files");
  const files = ((listing.files || []).filter((item) => item.kind === "file" && !item.internal));
  const groups = { recent: files.slice(-12).reverse(), images: [], documents: [], code: [], model: [], other: [] };
  files.forEach((file) => {
    const bucket = fileCategory(file.path, file.category);
    (groups[bucket] || groups.other).push(file);
  });
  const section = (title, items) => `
    <section class="panel">
      <h2>${title}</h2>
      <div class="file-list compact">${items.slice(0, 14).map((file) => `<div class="file-item" data-open="${escapeHtml(file.path)}" data-kind="${fileCategory(file.path, file.category)}"><span>${escapeHtml(file.name || file.path.split("/").pop())}</span><span class="file-actions"><button type="button" class="tiny ghost" data-act="open" data-path="${escapeHtml(file.path)}">Open</button><button type="button" class="tiny ghost" data-act="preview" data-path="${escapeHtml(file.path)}">Preview</button><button type="button" class="tiny ghost" data-act="rename" data-path="${escapeHtml(file.path)}">Rename</button><button type="button" class="tiny ghost" data-act="delete" data-path="${escapeHtml(file.path)}">Delete</button><button type="button" class="tiny ghost" data-act="share" data-path="${escapeHtml(file.path)}">Share</button></span></div>`).join("") || '<p class="muted">Nothing here yet.</p>'}</div>
    </section>`;
  root.innerHTML = `
    <div class="panel-head"><h2>Files</h2><input id="files-search" placeholder="Search files" /></div>
    <div class="workbench files-workbench">
      ${section("Recent", groups.recent)}
      ${section("Images", groups.images)}
      ${section("Documents", groups.documents)}
      ${section("Code", groups.code)}
      ${section("3D", groups.model)}
      ${section("Other", groups.other)}
    </div>`;
  root.querySelectorAll("[data-open]").forEach((el) => {
    el.onclick = (event) => {
      if (event.target && event.target.dataset && event.target.dataset.act) return;
      openWorkspaceFile(el.dataset.open);
    };
  });
  root.querySelectorAll("[data-act]").forEach((btn) => {
    btn.onclick = async (event) => {
      event.stopPropagation();
      const act = btn.dataset.act;
      const path = btn.dataset.path;
      if (!path) return;
      if (act === "open" || act === "preview") {
        await openWorkspaceFile(path);
        return;
      }
      if (act === "rename") {
        const next = window.prompt("New file name", path.split("/").pop());
        if (!next) return;
        const parent = path.includes("/") ? path.slice(0, path.lastIndexOf("/") + 1) : "";
        try {
          const data = await api(`/api/workspace/file?path=${encodeURIComponent(path)}`);
          await api("/api/workspace/file", { method: "PUT", body: JSON.stringify({ path: parent + next, content: data.content || "" }) });
          await api(`/api/workspace/file?path=${encodeURIComponent(path)}`, { method: "DELETE" });
          await renderWorkspace();
        } catch (error) {
          addMessage("assistant", `Rename failed: ${error.message}`, [], "error");
        }
        return;
      }
      if (act === "delete") {
        if (!window.confirm(`Delete ${path}?`)) return;
        try {
          await api(`/api/workspace/file?path=${encodeURIComponent(path)}`, { method: "DELETE" });
          await renderWorkspace();
        } catch (error) {
          addMessage("assistant", `Delete failed: ${error.message}`, [], "error");
        }
        return;
      }
      if (act === "share") {
        try {
          const data = await api(`/api/workspace/file?path=${encodeURIComponent(path)}`);
          const blob = new Blob([data.content || ""], { type: "text/plain" });
          const a = document.createElement("a");
          a.href = URL.createObjectURL(blob);
          a.download = path.split("/").pop();
          a.click();
        } catch (error) {
          addMessage("assistant", `Share failed: ${error.message}`, [], "error");
        }
      }
    };
  });
  const search = document.getElementById("files-search");
  if (search) {
    search.oninput = () => {
      const q = search.value.trim().toLowerCase();
      root.querySelectorAll(".file-item").forEach((item) => {
        item.hidden = !!(q && !item.textContent.toLowerCase().includes(q));
      });
    };
  }
}

function fileCategory(path, category) {
  if (category && ["images", "image", "documents", "code", "model", "other"].includes(category)) {
    if (category === "image") return "images";
    if (category === "pdf") return "documents";
    return category === "web" ? "code" : category;
  }
  const lower = String(path || "").toLowerCase();
  if (/\.(png|jpe?g|gif|webp|svg)$/.test(lower)) return "images";
  if (/\.(pdf|docx?|txt|md)$/.test(lower)) return "documents";
  if (/\.(glb|gltf|obj|fbx)$/.test(lower)) return "model";
  if (/\.(py|js|ts|html?|css|json|sh)$/.test(lower)) return "code";
  return "other";
}

function isCodePath(path) {
  const name = String(path || "").split("/").pop();
  if (!name || looksLikePromptPath(name)) return false;
  return /\.(py|js|ts|html?|css|json|md|txt|sh)$/i.test(name);
}

function looksLikePromptPath(path) {
  const name = String(path || "").split("/").pop().trim();
  if (!name) return true;
  if (/\s/.test(name) && !name.includes(".")) return true;
  return /^(create|make|build|write|generate)\b/i.test(name);
}

function isImagePath(path) {
  return /\.(png|jpe?g|gif|webp|svg)$/i.test(path || "");
}

function isPdfPath(path) {
  return /\.pdf$/i.test(path || "");
}

async function openWorkspaceFile(path) {
  if (isImagePath(path) || isPdfPath(path)) {
    state.filePath = path;
    setView("code");
    return;
  }
  if (/\.html?$/i.test(path)) {
    state.filePath = path;
    setView("code");
    return;
  }
  state.filePath = path;
  setView("code");
}

async function openFile(path, kind) {
  if (kind === "dir") return;
  if (looksLikePromptPath(path)) return;
  if (state.filePath && document.getElementById("editor")) {
    state.buffers[state.filePath] = document.getElementById("editor").value;
  }
  state.filePath = path;
  if (!isImagePath(path) && !isPdfPath(path) && !state.tabs.includes(path)) state.tabs.push(path);
  await renderCode();
}

async function renderCode() {
  const root = document.getElementById("view-code");
  const listing = await api("/api/workspace/files");
  const files = (listing.files || []).filter((item) => {
    if (item.kind !== "file") return !item.internal || state.developer;
    if (item.internal && !state.developer) return false;
    const rel = String(item.path || "").replace(/\\/g, "/").toLowerCase();
    if (!state.developer && (rel === "readme.md" || rel === "notes/inbox.md" || rel.startsWith("notes/"))) return false;
    return true;
  });
  const projectFiles = files.filter((item) => item.kind === "file" && String(item.path).startsWith("projects/"));
  const codeFiles = projectFiles.length ? projectFiles : files.filter((item) => item.kind === "file" && isCodePath(item.path));
  if (!files.find((item) => item.path === state.filePath && item.kind === "file") || looksLikePromptPath(state.filePath) || isImagePath(state.filePath)) {
    const first = codeFiles[0]
      || files.find((item) => item.kind === "file" && !looksLikePromptPath(item.path) && !isImagePath(item.path));
    if (first && (!state.filePath || looksLikePromptPath(state.filePath) || state.filePath === "main.py")) state.filePath = first.path;
  }
  const mediaFile = isImagePath(state.filePath) || isPdfPath(state.filePath);
  let content = mediaFile ? "" : state.buffers[state.filePath];
  let mediaSrc = "";
  if (content == null || mediaFile) {
    try {
      const data = await api(`/api/workspace/file?path=${encodeURIComponent(state.filePath)}`);
      if (data.content_base64) {
        const mime = isPdfPath(state.filePath) ? "application/pdf" : (/\.png$/i.test(state.filePath) ? "image/png" : /\.webp$/i.test(state.filePath) ? "image/webp" : /\.gif$/i.test(state.filePath) ? "image/gif" : "image/jpeg");
        mediaSrc = `data:${mime};base64,${data.content_base64}`;
      } else {
        content = data.content || "";
        state.buffers[state.filePath] = content;
      }
    } catch (_error) {
      content = "";
    }
  }
  const dirty = !!state.dirty[state.filePath];
  const htmlPreview = findHtmlPreview(files);
  const showPreview = Boolean(htmlPreview) && !mediaFile;
  const viewer = mediaFile
    ? (isPdfPath(state.filePath)
      ? `<iframe class="file-viewer" title="Document" src="${mediaSrc}"></iframe>`
      : `<img class="file-viewer" alt="" src="${mediaSrc}" />`)
    : `<div class="editor-wrap"><pre id="line-gutter" class="line-gutter" aria-hidden="true">1</pre><textarea id="editor" class="editor" spellcheck="false"></textarea></div>`;
  root.innerHTML = `
    <div class="code-workspace">
      <div class="code-toolbar">
        <div class="code-tabs">${(state.tabs || [state.filePath]).map((path) => `<button class="code-tab${path === state.filePath ? " active" : ""}" data-tab="${escapeHtml(path)}" type="button">${escapeHtml((path || "").split("/").pop())}</button>`).join("")}</div>
        <div class="code-actions">
          <button id="run-file" type="button">Run</button>
          <button id="test-file" type="button">Test</button>
          <button id="preview-file" type="button">Preview</button>
          <button id="save-file" type="button">Save</button>
          <button id="format-file" type="button">Format</button>
          <button id="find-file" type="button">Find</button>
          <button id="stop-preview" type="button">Stop</button>
          <button id="export-file" type="button">Export</button>
          <button id="delete-file" type="button">Delete</button>
        </div>
      </div>
      <div class="code-instruction">
        <input id="code-ask" placeholder="Create a Python calculator." />
        <button id="ai-file" type="button">Ask KRYPTON</button>
      </div>
      <div id="code-status" class="code-status"${state.codingStatus ? "" : " hidden"}>${escapeHtml(state.codingStatus || "")}</div>
      <div class="code-layout ${showPreview ? "has-preview" : "no-preview"}">
        <div class="file-list">
          <h2>Explorer</h2>
          ${codeFiles.map((file) => `<div class="file-item${file.path === state.filePath ? " active" : ""}" data-path="${escapeHtml(file.path)}" data-kind="${file.kind}">${escapeHtml(file.name || file.path.split("/").pop())}</div>`).join("") || '<p class="muted">Ask KRYPTON to create a project.</p>'}
          <form id="new-file" class="split-form">
            <input id="new-path" placeholder="new file.py" />
            <button type="submit">New</button>
          </form>
        </div>
        <div class="editor-pane">
          <div class="editor-meta muted">${escapeHtml(state.filePath || "")} · ${mediaFile ? (isPdfPath(state.filePath) ? "document" : "image") : (dirty ? "unsaved" : "saved")}</div>
          ${viewer}
        </div>
        <div class="preview-pane${showPreview ? "" : " collapsed"}">
          <h2>Preview</h2>
          <iframe id="live-preview" title="Live preview" sandbox="allow-scripts allow-same-origin"></iframe>
        </div>
      </div>
      <pre id="term-out" class="term" hidden></pre>
    </div>`;
  const editor = document.getElementById("editor");
  const gutter = document.getElementById("line-gutter");
  const syncGutter = () => {
    if (!editor || !gutter) return;
    const count = Math.max(1, String(editor.value || "").split("\n").length);
    gutter.textContent = Array.from({ length: count }, (_, i) => String(i + 1)).join("\n");
    gutter.scrollTop = editor.scrollTop;
  };
  if (editor) {
    editor.value = content || "";
    syncGutter();
    let autosaveTimer = 0;
    editor.oninput = () => {
      state.dirty[state.filePath] = true;
      state.buffers[state.filePath] = editor.value;
      const meta = root.querySelector(".editor-meta");
      if (meta) meta.textContent = `${state.filePath} · unsaved`;
      syncGutter();
      window.clearTimeout(autosaveTimer);
      autosaveTimer = window.setTimeout(async () => {
        try {
          await api("/api/workspace/file", { method: "PUT", body: JSON.stringify({ path: state.filePath, content: editor.value }) });
          state.dirty[state.filePath] = false;
          if (meta) meta.textContent = `${state.filePath} · saved`;
        } catch (_err) {}
      }, 1400);
    };
    editor.onscroll = syncGutter;
    editor.onkeydown = (event) => {
      if (event.key === "Tab") {
        event.preventDefault();
        const start = editor.selectionStart;
        const end = editor.selectionEnd;
        editor.setRangeText("    ", start, end, "end");
        editor.dispatchEvent(new Event("input"));
      }
    };
  }
  root.querySelectorAll(".file-item").forEach((item) => {
    item.onclick = () => openFile(item.dataset.path, item.dataset.kind);
  });
  root.querySelectorAll(".code-tab").forEach((tab) => {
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
    if (looksLikePromptPath(path) && !path.endsWith("/")) {
      await sendMessage(path);
      return;
    }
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
    if (!editor) return;
    await api("/api/workspace/file", { method: "PUT", body: JSON.stringify({ path: state.filePath, content: editor.value }) });
    state.dirty[state.filePath] = false;
    state.buffers[state.filePath] = editor.value;
    await loadActivity();
    await renderCode();
  };
  const pythonRunCommand = (path) => {
    const name = (path || "").split("/").pop() || "";
    if (/calc/i.test(name)) return `python ${path} 12*8`;
    return `python ${path}`;
  };
  const runTerm = async (command) => {
    const token = (state.codeRunToken = (state.codeRunToken || 0) + 1);
    state.codingRunSettled = false;
    if (state.termAbort) {
      try { state.termAbort.abort("superseded"); } catch (_err) {}
    }
    const abort = new AbortController();
    state.termAbort = abort;
    applyCodingRunStatus("RUNNING", token);
    try {
      const result = await api("/api/workspace/terminal", { method: "POST", body: JSON.stringify({ command }), signal: abort.signal });
      const chunks = [`$ ${command}`];
      if (result.stdout) chunks.push(String(result.stdout).replace(/\s+$/, ""));
      if (result.stderr) chunks.push(String(result.stderr).replace(/\s+$/, ""));
      const code = result.code == null ? "?" : result.code;
      chunks.push(`exit ${code}`);
      const out = document.getElementById("term-out");
      if (out) {
        out.hidden = false;
        out.textContent = chunks.join("\n");
      }
      applyPythonRunResult(result, token);
      return result;
    } catch (error) {
      const aborted = error && (error.name === "AbortError" || /aborted/i.test(String(error.message || "")));
      const cancelled = aborted && /cancel|superseded/i.test(String((abort.reason || error.message || "")));
      const out = document.getElementById("term-out");
      if (out) {
        out.hidden = false;
        out.textContent = cancelled
          ? `$ ${command}\ncancelled\nexit 130`
          : `$ ${command}\n${error.message}\nexit 1`;
      }
      applyCodingRunStatus(cancelled ? "CANCELLED" : "ERROR", token);
      return null;
    }
  };
  const runBtn = document.getElementById("run-file");
  if (runBtn) runBtn.onclick = async () => {
    const path = state.filePath || "";
    if (path.endsWith(".py")) {
      await runTerm(pythonRunCommand(path));
      return;
    }
    if (/\.(sql|json|ts)$/i.test(path)) {
      const out = document.getElementById("term-out");
      if (out) {
        out.hidden = false;
        out.textContent = `Unsupported runtime for ${path}. The file is saved, but this APK does not execute that language.`;
      }
      applyCodingRunStatus("ERROR", state.codeRunToken);
      return;
    }
    if (/\.sh$/i.test(path)) {
      await runTerm(`bash ${path}`);
      return;
    }
    updateLivePreview(files);
  };
  const testBtn = document.getElementById("test-file");
  if (testBtn) testBtn.onclick = async () => {
    if (state.filePath && state.filePath.endsWith(".py")) {
      await runTerm(`python -m py_compile ${state.filePath}`);
    } else updateLivePreview(files);
  };
  const previewBtn = document.getElementById("preview-file");
  if (previewBtn) previewBtn.onclick = () => updateLivePreview(files);
  const stopBtn = document.getElementById("stop-preview");
  if (stopBtn) stopBtn.onclick = () => {
    if (state.termAbort) {
      try { state.termAbort.abort("cancelled"); } catch (_err) {}
      applyCodingRunStatus("CANCELLED", state.codeRunToken);
    }
    const frame = document.getElementById("live-preview");
    if (frame) frame.srcdoc = "<p style='padding:16px;font-family:sans-serif'>Preview stopped.</p>";
  };
  const formatBtn = document.getElementById("format-file");
  if (formatBtn) formatBtn.onclick = () => {
    if (!editor) return;
    const formatted = editor.value.replace(/\t/g, "    ").replace(/[ \t]+$/gm, "").replace(/\s*$/, "\n");
    editor.value = formatted;
    editor.dispatchEvent(new Event("input"));
  };
  const findBtn = document.getElementById("find-file");
  if (findBtn) findBtn.onclick = () => {
    if (!editor) return;
    const query = window.prompt("Find in file");
    if (!query) return;
    const idx = editor.value.indexOf(query);
    if (idx < 0) {
      setCodingStatus("No match.");
      return;
    }
    editor.focus();
    editor.setSelectionRange(idx, idx + query.length);
    setCodingStatus("");
  };
  const exportBtn = document.getElementById("export-file");
  if (exportBtn) exportBtn.onclick = () => {
    if (!editor) return;
    const blob = new Blob([editor.value], { type: "text/plain" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = (state.filePath || "file").split("/").pop();
    a.click();
  };
  const deleteBtn = document.getElementById("delete-file");
  if (deleteBtn) {
    deleteBtn.onclick = async () => {
      const path = state.filePath;
      if (!path || !window.confirm(`Delete ${path}?`)) return;
      try {
        await api(`/api/workspace/file?path=${encodeURIComponent(path)}`, { method: "DELETE" });
        state.tabs = state.tabs.filter((tab) => tab !== path);
        delete state.buffers[path];
        delete state.dirty[path];
        state.filePath = state.tabs[0] || "main.py";
        await renderCode();
      } catch (error) {
        const out = document.getElementById("term-out");
        if (out) out.textContent = `delete failed: ${error.message}`;
      }
    };
  }
  const newBtn = document.getElementById("new-file-btn");
  if (newBtn) newBtn.onclick = () => document.getElementById("new-path") && document.getElementById("new-path").focus();
  const askBtn = document.getElementById("ai-file");
  if (askBtn) askBtn.onclick = () => {
    const box = document.getElementById("code-ask");
    const ask = ((box && box.value) || "").trim() || window.prompt("Ask KRYPTON to build or edit this project");
    if (ask) {
      setCodingStatus("Creating...");
      if (box) box.value = "";
      submitMessage(ask);
    }
  };
  updateLivePreview(files);
}

function speakAloud(text, lang) {
  const clean = jarvisSpeakText(String(text || ""));
  if (!clean) return;
  setAvatarState("speaking");
  if (lang && NativeVoice.setLanguage) NativeVoice.setLanguage(lang);
  if (nativeVoiceActive()) {
    NativeVoice.speakForced(clean);
  } else {
    VoiceProvider.speak(clean, null, () => setAvatarState("idle"), () => setAvatarState("idle"));
  }
}

function projectDirFor(path) {
  const parts = String(path || "").replace(/\\/g, "/").split("/").filter(Boolean);
  if (parts[0] === "projects" && parts.length >= 2) return parts.slice(0, 2).join("/");
  return parts.slice(0, -1).join("/");
}

function findHtmlPreview(files) {
  const current = state.filePath || "";
  const dir = projectDirFor(current);
  const listed = files || [];
  const inProject = listed.find((item) => item.kind === "file" && /\.html?$/i.test(item.path || "") && dir && item.path.startsWith(dir + "/"));
  if (inProject) return inProject;
  if (current && /\.html?$/i.test(current)) return { path: current };
  return null;
}

function inlinePreviewDocument(html, css, js) {
  let doc = String(html || "");
  doc = doc.replace(/<link\b[^>]*rel=["']stylesheet["'][^>]*>/gi, "");
  doc = doc.replace(/<script\b[^>]*\bsrc=["'][^"']+["'][^>]*>\s*<\/script>/gi, "");
  if (css) {
    const style = `<style>${css}</style>`;
    doc = /<\/head>/i.test(doc) ? doc.replace(/<\/head>/i, `${style}</head>`) : `${style}${doc}`;
  }
  if (js) {
    const script = `<script>${js}<\/script>`;
    doc = /<\/body>/i.test(doc) ? doc.replace(/<\/body>/i, `${script}</body>`) : `${doc}${script}`;
  }
  return doc;
}
window.KryptonPreview = { inlinePreviewDocument, findHtmlPreview, projectDirFor };

function setPreviewVisible(show) {
  const layout = document.querySelector("#view-code .code-layout");
  const pane = document.querySelector("#view-code .preview-pane");
  if (layout) {
    layout.classList.toggle("has-preview", !!show);
    layout.classList.toggle("no-preview", !show);
  }
  if (pane) pane.classList.toggle("collapsed", !show);
}

function updateLivePreview(files) {
  const frame = document.getElementById("live-preview");
  const htmlFile = findHtmlPreview(files);
  const path = htmlFile && htmlFile.path;
  if (!path) {
    setPreviewVisible(false);
    if (frame) frame.srcdoc = "";
    return;
  }
  setPreviewVisible(true);
  if (!frame) return;
  const html = state.buffers[path] || "";
  const dir = path.split("/").slice(0, -1).join("/");
  const cssPath = `${dir}/styles.css`;
  const jsPath = `${dir}/app.js`;
  const css = state.buffers[cssPath] || "";
  const js = state.buffers[jsPath] || "";
  let doc = inlinePreviewDocument(html, css, js);
  if (!html || html.length < 20) {
    Promise.all([
      api(`/api/workspace/file?path=${encodeURIComponent(path)}`).catch(() => ({ content: "" })),
      api(`/api/workspace/file?path=${encodeURIComponent(cssPath)}`).catch(() => ({ content: "" })),
      api(`/api/workspace/file?path=${encodeURIComponent(jsPath)}`).catch(() => ({ content: "" })),
    ]).then(([h, c, j]) => {
      state.buffers[path] = h.content || "";
      state.buffers[cssPath] = c.content || "";
      state.buffers[jsPath] = j.content || "";
      updateLivePreview((files || []).concat([{ kind: "file", path }]));
    });
    return;
  }
  frame.srcdoc = doc;
}

async function renderPulse(query = "top stories", refresh = false) {
  const root = document.getElementById("view-pulse");
  root.innerHTML = `<p class="muted">Loading live sources…</p>`;
  try {
    const data = await api(`/api/news?q=${encodeURIComponent(query)}&refresh=${refresh ? "1" : "0"}`);
    const items = data.items || [];
    const emptyNote = (!items.length && (data.message || (data.status === "unavailable" ? "Live news unavailable." : data.status === "no_new" ? "No new stories are currently available." : "")))
      ? `<p class="muted">${escapeHtml(data.message || (data.status === "unavailable" ? "Live news unavailable." : "No new stories are currently available."))}</p>`
      : "";
    root.innerHTML = `
      <div class="panel-head"><h2>Official news</h2><span class="muted">${escapeHtml(data.status)}${(data.errors || []).length ? " · some feeds unreachable" : " · BBC / NPR / NASA / Guardian / Reuters / GOV.UK"}</span></div>
      <form id="pulse-form" class="split-form">
        <input id="pulse-q" value="${escapeHtml(query)}" />
        <button type="submit">Search</button>
        <button id="pulse-refresh" class="tiny" type="button">Refresh</button>
      </form>
      ${emptyNote}
      <div class="pulse-layout${items[0] && items[0].snippet ? "" : " no-preview"}">
        <div class="news-grid">
          ${items.map((item, index) => `
            <article class="news-item" data-index="${index}">
              <div class="row">
                <a href="${escapeHtml(item.url)}" target="_blank" rel="noreferrer">${escapeHtml(item.title)}</a>
                <button class="read-aloud-btn" data-speak="${index}" type="button" title="Read Aloud">🔊 Read</button>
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
    const show = async (item) => {
      preview.classList.remove("collapsed");
      preview.innerHTML = `<h2>Preview</h2><p class="muted">Opening article…</p>`;
      let body = plainText(item.snippet);
      try {
        const page = await api("/api/web/read", { method: "POST", body: JSON.stringify({ url: item.url }) });
        body = plainText(page.summary || page.snippet || page.text || body);
      } catch (_err) {
        body = body || "";
      }
      if (!body) {
        preview.innerHTML = `<h2>Preview</h2>
          <p><a href="${escapeHtml(item.url)}" target="_blank" rel="noreferrer">${escapeHtml(item.title)}</a></p>
          <p class="muted">No article text is available from this source. Open the link to read it.</p>
          <button id="preview-speak-btn" class="tiny" type="button">🔊 Read Aloud</button>`;
      } else {
        preview.innerHTML = `<h2>Preview</h2>
          <p><a href="${escapeHtml(item.url)}" target="_blank" rel="noreferrer">${escapeHtml(item.title)}</a></p>
          <p class="muted">Source: ${escapeHtml(item.source)}</p>
          <p>${escapeHtml(body.slice(0, 900))}</p>
          <button id="preview-speak-btn" class="tiny" type="button">🔊 Read Aloud</button>`;
      }
      const speakBtn = document.getElementById("preview-speak-btn");
      if (speakBtn) {
        speakBtn.onclick = () => {
          speakAloud(`${item.title}. ${body || item.source}`, state.voiceLanguage === "hi" ? "hi" : "auto");
        };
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
        if (item) {
          speakAloud(`${item.title}. Reported by ${item.source}. ${plainText(item.snippet)}`, state.voiceLanguage === "hi" ? "hi" : "auto");
        }
      };
    });
    document.getElementById("pulse-form").onsubmit = (event) => {
      event.preventDefault();
      renderPulse(document.getElementById("pulse-q").value.trim(), false);
    };
    document.getElementById("pulse-refresh").onclick = () => renderPulse(document.getElementById("pulse-q").value.trim(), true);
  } catch (error) {
    root.innerHTML = `<div class="panel"><h2>Live news unavailable</h2><p class="muted">Trusted feeds could not be reached: ${escapeHtml(error.message)}. No headlines were invented.</p></div>`;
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

const DEFAULT_GEMINI_MODEL = "gemini-3.5-flash";
const DEFAULT_GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta";

const API_PRESETS = {
  openai: { provider: "openai-compatible", base: "https://api.openai.com/v1", model: "gpt-4o-mini" },
  groq: { provider: "openai-compatible", base: "https://api.groq.com/openai/v1", model: "llama-3.1-8b-instant" },
  openrouter: { provider: "openai-compatible", base: "https://openrouter.ai/api/v1", model: "openai/gpt-4o-mini" },
  gemini: { provider: "gemini", base: DEFAULT_GEMINI_BASE, model: DEFAULT_GEMINI_MODEL },
  custom: { provider: "openai-compatible", base: "https://api.openai.com/v1", model: "gpt-4o-mini" },
  local: { provider: "local-reasoner", base: "", model: "krypton-local-reasoner" },
};

function isObsoleteGeminiModel(model) {
  const name = String(model || "").replace(/^models\//, "").toLowerCase();
  if (!name) return true;
  if (name.startsWith("gemini-1.")) return true;
  if (name.startsWith("gemini-2.0-flash") && !name.includes("lite")) return true;
  return ["gemini-pro", "gemini-pro-vision"].includes(name);
}

function canonicalGeminiModel(model) {
  const name = String(model || "").replace(/^models\//, "").trim();
  return isObsoleteGeminiModel(name) ? DEFAULT_GEMINI_MODEL : name || DEFAULT_GEMINI_MODEL;
}

function sanitizePastedUrl(raw) {
  let text = String(raw || "").trim();
  if (!text) return "";
  text = text.replace(/\\\n/g, " ").replace(/\\\r\n/g, " ").replace(/\r\n/g, " ").replace(/\n/g, " ");
  const looksLikeCommand = /^curl\b/i.test(text) || /\s-[A-Za-z]/.test(text) || / -H /i.test(` ${text} `) || / -d /i.test(` ${text} `) || /\s/.test(text);
  if (looksLikeCommand) {
    const match = text.match(/https?:\/\/[^\s"'<>\\]+/i);
    if (!match) return "";
    text = match[0];
  }
  text = text.replace(/^['"]|['"]$/g, "");
  text = text.split("?")[0];
  text = text.replace(/\/+$/, "");
  text = text.replace(/:(stream)?generateContent\/?$/i, "");
  text = text.replace(/\/models\/[^/]+$/, "");
  if (/\bcurl\b|\s-H\b|\s-d\b/i.test(text)) return "";
  return text.replace(/\/+$/, "");
}

function isBlockedUrl(url) {
  const value = String(url || "").trim().toLowerCase();
  if (!value) return false;
  return /^(javascript|data|file|about|blob|vbscript):/.test(value);
}

function validateBaseUrlField(form, statusEl) {
  if (!form || !form.llm_base_url) return true;
  const raw = form.llm_base_url.value.trim();
  if (!raw) return true;
  if (isBlockedUrl(raw)) {
    setApiStatus(statusEl, "bad", "Invalid Base URL. Enter only the Gemini API base URL.");
    return false;
  }
  const cleaned = sanitizePastedUrl(raw);
  if (!cleaned || !/^https?:\/\//i.test(cleaned) || /\s/.test(cleaned) || /\bcurl\b/i.test(cleaned)) {
    setApiStatus(statusEl, "bad", "Invalid Base URL. Enter only the Gemini API base URL.");
    return false;
  }
  form.llm_base_url.value = /generativelanguage\.googleapis\.com/i.test(cleaned) ? normalizeGeminiBase(cleaned) : cleaned;
  return true;
}

function normalizeGeminiBase(url) {
  let raw = sanitizePastedUrl(url) || DEFAULT_GEMINI_BASE;
  raw = raw.split("?")[0].replace(/\/+$/, "");
  raw = raw.replace(/\/v1be$/, "/v1beta").replace(/\/v1bet$/, "/v1beta");
  const suffixes = ["/openai/v1/chat/completions", "/openai/chat/completions", "/chat/completions", "/openai/v1", "/openai", "/models"];
  for (const suffix of suffixes) {
    if (raw.endsWith(suffix)) {
      raw = raw.slice(0, -suffix.length);
      break;
    }
  }
  raw = raw.replace(/\/+$/, "").replace(/(\/v1beta)+/g, "/v1beta");
  if (raw.includes("/v1beta")) raw = raw.slice(0, raw.indexOf("/v1beta") + "/v1beta".length);
  else if (!/\/v1$/.test(raw)) raw = `${raw.replace(/\/+$/, "")}/v1beta`;
  return raw;
}

function looksLikeGeminiConfig(data) {
  const url = String((data && data.llm_base_url) || "");
  const model = String((data && data.llm_model) || "");
  const provider = String((data && data.llm_provider) || "").toLowerCase();
  return provider === "gemini" || provider === "google" || provider === "google-gemini"
    || url.includes("generativelanguage.googleapis.com")
    || /^gemini/i.test(model);
}

function detectPreset(data) {
  const url = String(data.llm_base_url || "");
  if (looksLikeGeminiConfig(data) && data.llm_api_key_set) return "gemini";
  if ((data.llm_provider || "") === "local-reasoner" || data.local_only) return "local";
  if (url.includes("groq.com")) return "groq";
  if (url.includes("openrouter.ai")) return "openrouter";
  if (looksLikeGeminiConfig(data)) return "gemini";
  if (url.includes("openai.com") || !url) return "openai";
  return "custom";
}

function setFormValue(el, value) {
  if (!el || value == null) return;
  if (el.tagName === "SELECT") {
    const exists = [...el.options].some((opt) => opt.value === value);
    if (!exists) {
      const opt = document.createElement("option");
      opt.value = value;
      opt.textContent = value;
      el.appendChild(opt);
    }
  }
  el.value = value;
}

function applyPresetToForm(form, presetId) {
  const spec = API_PRESETS[presetId] || API_PRESETS.custom;
  if (form.preset) form.preset.value = presetId;
  if (form.llm_base_url && spec.base) form.llm_base_url.value = spec.base;
  if (form.llm_model && spec.model && (!form.llm_model.value || presetId !== "custom" || isObsoleteGeminiModel(form.llm_model.value))) {
    setFormValue(form.llm_model, spec.model);
  }
  if (presetId === "gemini") {
    if (form.llm_base_url) form.llm_base_url.value = DEFAULT_GEMINI_BASE;
    if (form.llm_model) setFormValue(form.llm_model, canonicalGeminiModel(form.llm_model.value));
  }
  const local = presetId === "local";
  ["llm_api_key", "llm_model", "llm_base_url"].forEach((name) => {
    if (form[name]) form[name].disabled = local && name !== "llm_model";
  });
}

function collectApiPayload(form) {
  const presetId = (form.preset && form.preset.value) || "custom";
  const spec = API_PRESETS[presetId] || API_PRESETS.custom;
  const key = (form.llm_api_key && form.llm_api_key.value.trim()) || "";
  const rawBase = (form.llm_base_url && form.llm_base_url.value.trim()) || spec.base || "";
  if (rawBase && isBlockedUrl(rawBase)) {
    return { error: "Invalid Base URL. Enter only the Gemini API base URL." };
  }
  let base = sanitizePastedUrl(rawBase);
  if (rawBase && !base) {
    return { error: "Invalid Base URL. Enter only the Gemini API base URL." };
  }
  let model = ((form.llm_model && form.llm_model.value.trim()) || spec.model || "");
  if (/generativelanguage\.googleapis\.com/i.test(base) || /^gemini/i.test(model) || presetId === "gemini") {
    base = normalizeGeminiBase(base);
    model = canonicalGeminiModel(model);
    if (form.llm_base_url) form.llm_base_url.value = base;
    return {
      preset: "gemini",
      llm_provider: "gemini",
      llm_base_url: base,
      llm_model: model,
      llm_api_key: key,
      cloud_ai_enabled: true,
      local_only: false,
    };
  }
  if (form.llm_base_url && base) form.llm_base_url.value = base;
  return {
    preset: presetId,
    llm_provider: spec.provider,
    llm_base_url: base,
    llm_model: model,
    llm_api_key: key,
    cloud_ai_enabled: spec.provider !== "local-reasoner",
    local_only: spec.provider === "local-reasoner",
  };
}

function friendlyClientError(message) {
  const text = String(message || "");
  if (/TIMEOUT/i.test(text) || /did not finish responding/i.test(text)) {
    return "That request timed out. I stopped waiting so KRYPTON would not stay in WORKING.";
  }
  if (/aborted|AbortError|CANCELLED|ABORTED/i.test(text)) {
    return "That request was cancelled before it finished.";
  }
  if (/429|quota|rate limit/i.test(text)) {
    return "Gemini is rate limited. I stopped retrying so KRYPTON would not keep spinning.";
  }
  if (/without having called|streaming response content/i.test(text)) {
    return "The cloud model stream failed. Try again, or open Settings and tap Test Connection.";
  }
  return text.replace(/^Error:\s*/i, "") || "I could not complete that request.";
}

function pythonExecutionState(result) {
  if (!result) return "ERROR";
  const explicit = String(result.state || "").toUpperCase();
  if (explicit === "SUCCESS" || explicit === "ERROR" || explicit === "TIMEOUT" || explicit === "CANCELLED") return explicit;
  if (result.cancelled) return "CANCELLED";
  const code = Number(result.code);
  if (result.timed_out || code === 124) return "TIMEOUT";
  if (result.ok === false || (Number.isFinite(code) && code !== 0)) return "ERROR";
  return "SUCCESS";
}

function applyCodingRunStatus(label, token) {
  if (token !== state.codeRunToken) return false;
  const text = String(label || "").toUpperCase();
  if (state.codingRunSettled && text === "RUNNING") return false;
  const previous = state.codingStatus;
  if (text === "RUNNING") {
    state.codingRunSettled = false;
    setCodingStatus("RUNNING");
    setAiChrome("RUNNING");
    return true;
  }
  if (text === "SUCCESS") {
    state.codingRunSettled = true;
    setCodingStatus("SUCCESS");
    if (previous === "RUNNING") setAiChrome("READY");
    return true;
  }
  if (text === "ERROR") {
    state.codingRunSettled = true;
    setCodingStatus("ERROR");
    if (previous === "RUNNING") setAiChrome("ERROR");
    return true;
  }
  if (text === "TIMEOUT") {
    state.codingRunSettled = true;
    setCodingStatus("TIMEOUT");
    if (previous === "RUNNING") setAiChrome("TIMEOUT");
    return true;
  }
  if (text === "CANCELLED") {
    state.codingRunSettled = true;
    setCodingStatus("CANCELLED");
    if (previous === "RUNNING") setAiChrome("ERROR");
    return true;
  }
  setCodingStatus(label);
  return true;
}

function applyPythonRunResult(result, token) {
  return applyCodingRunStatus(pythonExecutionState(result), token);
}

function setCodingStatus(label) {
  const text = String(label || "");
  if (state.codingRunSettled && text === "RUNNING") return;
  state.codingStatus = text;
  const el = document.getElementById("code-status");
  if (!el) return;
  el.hidden = !text;
  el.classList.toggle("hidden", !text);
  el.textContent = text;
}

function setApiStatus(el, kind, text) {
  if (!el) return;
  el.className = `api-status ${kind || ""}`;
  el.textContent = text || "";
}

function setCloudBanner(configured) {
  const banner = document.getElementById("cloud-banner");
  if (!banner) return;
  const skipped = localStorage.getItem("krypton.skipCloud") === "true";
  banner.hidden = !!configured || skipped;
}

function showApiSetup(show) {
  const modal = document.getElementById("api-setup");
  if (!modal) return;
  modal.hidden = !show;
}

async function skipLocalMode(statusEl) {
  localStorage.setItem("krypton.skipCloud", "true");
  const result = await api("/api/settings/test", { method: "POST", body: JSON.stringify({ skip: "local" }) });
  setApiStatus(statusEl, "ok", result.message || "Using local KRYPTON.");
  showApiSetup(false);
  setCloudBanner(true);
  await loadHealth();
  return result;
}

async function testAndActivate(form, statusEl) {
  const payload = collectApiPayload(form);
  if (payload.error) {
    setApiStatus(statusEl, "bad", payload.error);
    return { ok: false, kind: "invalid_url", message: payload.error };
  }
  if (payload.llm_provider === "local-reasoner") return skipLocalMode(statusEl);
  if (!payload.llm_api_key && !(form.llm_api_key && form.llm_api_key.placeholder && /keep|stored|••••/.test(form.llm_api_key.placeholder))) {
    setApiStatus(statusEl, "bad", "Paste an API key, or choose Skip / Local.");
    showApiSetup(true);
    return { ok: false };
  }
  setApiStatus(statusEl, "testing", "CONNECTING");
  try {
    if (payload.llm_api_key && window.KryptonAndroid && window.KryptonAndroid.saveSecret) {
      window.KryptonAndroid.saveSecret("llm_api_key", payload.llm_api_key);
    }
    const extra = form.id === "settings-form" ? collectSettingsExtras(form) : {};
    const saveBody = { ...extra, ...payload };
    if (!saveBody.llm_api_key) delete saveBody.llm_api_key;
    if (!payload.llm_api_key) delete payload.llm_api_key;
    const saved = await api("/api/settings", { method: "PUT", body: JSON.stringify(saveBody) }).catch((error) => {
      throw error;
    });
    if (saved && saved.llm_base_url && form.llm_base_url) form.llm_base_url.value = saved.llm_base_url;
    const result = await api("/api/settings/test", { method: "POST", body: JSON.stringify(payload) });
    if (result.base_url && form.llm_base_url) form.llm_base_url.value = result.base_url;
    else if (result.provider === "gemini" && form.llm_base_url) form.llm_base_url.value = DEFAULT_GEMINI_BASE;
    if (result.ok && result.mode === "cloud" && result.state === "CONNECTED") {
      localStorage.removeItem("krypton.skipCloud");
      if (result.model && form.llm_model) form.llm_model.value = result.model;
      setApiStatus(statusEl, "ok", result.message || "✓ CLOUD AI CONNECTED");
      showApiSetup(false);
      setCloudBanner(true);
      await loadHealth();
      return result;
    }
    if (result.state === "LOCAL_MODE" || result.state === "local" || result.mode === "local") {
      setApiStatus(statusEl, "ok", result.message || "Using local KRYPTON.");
      showApiSetup(false);
      await loadHealth();
      return result;
    }
    const warn = result.kind === "quota" || result.state === "RATE_LIMITED" || result.state === "NETWORK_ERROR";
    setApiStatus(statusEl, warn ? "warn" : "bad", result.message || "Cloud AI request failed.");
    if (result.kind === "quota" || result.state === "RATE_LIMITED") {
      showApiSetup(false);
    } else {
      showApiSetup(true);
      setCloudBanner(false);
    }
    await loadHealth();
    return result;
  } catch (error) {
    const text = error.message || "Cloud AI request failed.";
    setApiStatus(statusEl, /Invalid Base URL/i.test(text) ? "bad" : "bad", text);
    if (form.llm_base_url && form.llm_base_url.value) validateBaseUrlField(form, statusEl);
    return { ok: false };
  }
}

function changeApiKey(form, statusEl) {
  if (form && form.llm_api_key) {
    form.llm_api_key.value = "";
    form.llm_api_key.placeholder = "Paste a new API key";
    form.llm_api_key.focus();
  }
  setApiStatus(statusEl, "", "Paste a new API key, then tap Test Connection. The current key stays saved until you save a replacement.");
}

function collectSettingsExtras(form) {
  return {
    search_enabled: !!(form.search_enabled && form.search_enabled.checked),
    web_access: !!(form.search_enabled && form.search_enabled.checked),
    reveal_tool_details: !!(form.reveal_tool_details && form.reveal_tool_details.checked),
    reduce_motion: !!(form.reduce_motion && form.reduce_motion.checked),
    developer_mode: !!(form.developer_mode && form.developer_mode.checked),
    voice_language: (form.voice_language && form.voice_language.value) || "auto",
    hand_tracking: !!(form.hand_tracking && form.hand_tracking.checked),
    llm_temperature: Number((form.llm_temperature && form.llm_temperature.value) || 0.6),
  };
}

function bindApiForm(form, statusEl) {
  if (!form || form.dataset.bound === "1") return;
  form.dataset.bound = "1";
  if (form.preset) {
    form.preset.onchange = () => applyPresetToForm(form, form.preset.value);
  }
  if (form.llm_base_url) {
    const rewrite = () => validateBaseUrlField(form, statusEl);
    form.llm_base_url.addEventListener("blur", rewrite);
    form.llm_base_url.addEventListener("paste", () => setTimeout(rewrite, 0));
  }
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (form.id === "settings-form" && form.voice_output) {
      state.voiceOutput = form.voice_output.checked;
      localStorage.setItem("krypton.voiceOutput", state.voiceOutput ? "true" : "false");
      updateVoiceButtons();
      NativeVoice.setTtsEnabled(!!state.voiceOutput);
    }
    await testAndActivate(form, statusEl);
    if (form.id === "settings-form") {
      applyDeveloperMode(!!(form.developer_mode && form.developer_mode.checked));
      state.voiceLanguage = (form.voice_language && form.voice_language.value) || "auto";
      if (NativeVoice.bridge && NativeVoice.bridge.setLanguage) NativeVoice.bridge.setLanguage(state.voiceLanguage);
    }
  };
}

function maybeShowApiSetup(configured) {
  setCloudBanner(configured);
  if (configured) {
    showApiSetup(false);
    return;
  }
  if (localStorage.getItem("krypton.skipCloud") === "true") {
    showApiSetup(false);
    setCloudBanner(false);
    return;
  }
  showApiSetup(true);
}

async function renderSettings() {
  const root = document.getElementById("view-settings");
  const form = document.getElementById("settings-form");
  const data = await api("/api/settings");
  state.revealTools = data.reveal_tool_details !== false;
  state.reduceMotion = !!data.reduce_motion;
  document.body.classList.toggle("reduce-motion", state.reduceMotion);
  const label = document.getElementById("settings-provider-label");
  if (label) {
    const stateMap = {
      CONNECTED: "CONNECTED",
      RATE_LIMITED: "RATE LIMITED",
      AUTH_ERROR: "AUTH ERROR",
      MODEL_ERROR: "MODEL ERROR",
      NETWORK_ERROR: "NETWORK ERROR",
      CONNECTING: "CONNECTING",
      LOCAL_MODE: "LOCAL",
      NOT_CONFIGURED: "LOCAL",
      FAILED: "FAILED",
    };
    label.textContent = stateMap[data.cloud_state] || "LOCAL";
  }
  if (!form) {
    root.innerHTML = "<p class='muted'>Settings form failed to load.</p>";
    return;
  }
  const preset = detectPreset(data);
  applyPresetToForm(form, preset);
  if (preset === "gemini") {
    if (form.llm_base_url) form.llm_base_url.value = DEFAULT_GEMINI_BASE;
    if (form.llm_model) form.llm_model.value = canonicalGeminiModel(data.llm_model);
  } else {
    if (form.llm_base_url) form.llm_base_url.value = data.llm_base_url || form.llm_base_url.value;
    if (form.llm_model) form.llm_model.value = data.llm_model || "";
  }
  if (form.llm_api_key) {
    form.llm_api_key.value = "";
    form.llm_api_key.placeholder = data.llm_api_key_set ? `stored ${data.llm_api_key_preview} — paste to replace` : "Paste API key";
  }
  if (form.voice_output) form.voice_output.checked = !!state.voiceOutput;
  if (form.voice_language) form.voice_language.value = data.voice_language || "auto";
  if (form.search_enabled) form.search_enabled.checked = !!data.search_enabled;
  if (form.hand_tracking) form.hand_tracking.checked = !!data.hand_tracking;
  if (form.reduce_motion) form.reduce_motion.checked = !!data.reduce_motion;
  if (form.developer_mode) form.developer_mode.checked = !!data.developer_mode;
  if (form.reveal_tool_details) form.reveal_tool_details.checked = !!data.reveal_tool_details;
  if (form.llm_temperature) form.llm_temperature.value = String(data.llm_temperature ?? 0.6);
  const extra = document.getElementById("developer-extra");
  if (extra) extra.hidden = !data.developer_mode;
  if (form.developer_mode) {
    form.developer_mode.onchange = () => {
      if (extra) extra.hidden = !form.developer_mode.checked;
    };
  }
  const intro = form.querySelector(".api-panel .muted");
  if (intro) {
    if (data.cloud_state === "CONNECTED") {
      intro.textContent = "Cloud AI is connected. You can replace the key without rebuilding the APK.";
    } else if (data.cloud_state === "RATE_LIMITED") {
      intro.textContent = "Gemini quota/rate limit reached. The saved API key is kept. Tap Test connection again after the quota resets, or Change API to use a different key.";
    } else if (data.cloud_state === "AUTH_ERROR") {
      intro.textContent = "Authentication failed. Tap Change API to paste a different key, then Test connection.";
    } else {
      intro.textContent = "Cloud AI stays LOCAL until Test Connection succeeds against the selected Gemini model.";
    }
  }
  bindApiForm(form, document.getElementById("test-provider-out"));
  const testBtn = document.getElementById("test-provider");
  if (testBtn) testBtn.onclick = () => testAndActivate(form, document.getElementById("test-provider-out"));
  const changeBtn = document.getElementById("change-api");
  if (changeBtn) changeBtn.onclick = () => changeApiKey(form, document.getElementById("test-provider-out"));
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
  await submitMessage();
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
  await submitMessage();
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
  if (els.voiceOutToggle) {
    els.voiceOutToggle.textContent = state.voiceOutput ? "Voice On" : "Voice Off";
    els.voiceOutToggle.classList.toggle("active", state.voiceOutput);
    els.voiceOutToggle.title = state.voiceOutput
      ? "Spoken replies on for typed chat"
      : "Typed chat stays silent. Mic still speaks after you talk.";
  }
  if (NativeVoice.bridge && NativeVoice.bridge.setTtsEnabled) {
    NativeVoice.setTtsEnabled(!!state.voiceOutput);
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
  state.nativeVoice = NativeVoice.available();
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
if (els.voiceOutToggle) {
  els.voiceOutToggle.onclick = () => {
    state.voiceOutput = !state.voiceOutput;
    localStorage.setItem("krypton.voiceOutput", state.voiceOutput ? "true" : "false");
    updateVoiceButtons();
    if (!state.voiceOutput) {
      VoiceProvider.stopSpeaking();
      if (nativeVoiceActive()) NativeVoice.stopSpeaking();
    }
  };
}

async function boot() {
  playStartup();
  applyDeveloperMode(state.developer);
  updateVoiceButtons();
  bindScenePicker();
  bindProductionChrome();
  await loadHealth();
  const settings = await api("/api/settings").catch(() => ({}));
  state.revealTools = !!settings.reveal_tool_details;
  state.reduceMotion = !!settings.reduce_motion;
  state.developer = !!settings.developer_mode;
  state.voiceLanguage = settings.voice_language || "auto";
  if (NativeVoice.bridge && NativeVoice.bridge.setLanguage) NativeVoice.bridge.setLanguage(state.voiceLanguage);
  applyDeveloperMode(state.developer);
  document.body.classList.toggle("reduce-motion", state.reduceMotion);
  await restoreSession();
  await loadSessions();
  await loadMemory();
  await loadActivity();
  await loadRunHistory();
  const hash = location.hash.replace(/^#/, "");
  setView(TITLES[hash] && hash !== "command" ? hash : "chat");
  bindCloudSetupChrome();
  setTimeout(() => maybeShowApiSetup(settings.cloud_state === "CONNECTED" || !!settings.llm_api_key_set), 1600);
}

async function hydrateApiSetupForm(form) {
  if (!form) return;
  const data = await api("/api/settings").catch(() => null);
  if (!data) return;
  if (data.llm_api_key_set && looksLikeGeminiConfig(data)) {
    applyPresetToForm(form, "gemini");
    if (form.llm_model) form.llm_model.value = canonicalGeminiModel(data.llm_model);
    if (form.llm_base_url) form.llm_base_url.value = DEFAULT_GEMINI_BASE;
  } else if (data.llm_configured || data.llm_api_key_set) {
    applyPresetToForm(form, detectPreset(data));
    if (form.llm_base_url && data.llm_base_url) form.llm_base_url.value = data.llm_base_url;
    if (form.llm_model && data.llm_model) form.llm_model.value = data.llm_model;
  }
  if (form.llm_api_key && data.llm_api_key_set) {
    form.llm_api_key.value = "";
    form.llm_api_key.placeholder = `stored ${data.llm_api_key_preview || "key"} — paste to replace`;
  }
}

function bindCloudSetupChrome() {
  const setupForm = document.getElementById("api-setup-form");
  const setupStatus = document.getElementById("api-setup-status");
  if (setupForm) {
    applyPresetToForm(setupForm, setupForm.preset ? setupForm.preset.value : "gemini");
    bindApiForm(setupForm, setupStatus);
    hydrateApiSetupForm(setupForm);
  }
  const skip = document.getElementById("api-setup-skip");
  if (skip) skip.onclick = () => skipLocalMode(setupStatus);
  const test = document.getElementById("api-setup-test");
  if (test) test.onclick = () => testAndActivate(setupForm, setupStatus);
  const openBtn = document.getElementById("open-api-setup");
  if (openBtn) openBtn.onclick = () => {
    localStorage.removeItem("krypton.skipCloud");
    showApiSetup(true);
    setView("settings");
  };
  const bannerSkip = document.getElementById("banner-skip-local");
  if (bannerSkip) bannerSkip.onclick = () => skipLocalMode(setupStatus);
}

window.addEventListener("hashchange", () => {
  const name = location.hash.replace(/^#/, "");
  if (name && name !== state.view) setView(name, true);
});

boot();
setInterval(loadHealth, 45000);

function applyDeveloperMode(on) {
  state.developer = !!on;
  localStorage.setItem("krypton.developer", on ? "true" : "false");
  document.body.classList.toggle("developer-mode", !!on);
  const inspector = document.getElementById("inspector");
  const toggle = document.getElementById("inspector-toggle");
  if (inspector) inspector.hidden = !on;
  if (toggle) toggle.hidden = !on;
}

function playStartup() {
  const overlay = document.getElementById("startup");
  const status = document.getElementById("startup-status");
  if (overlay) overlay.classList.add("play");
  if (status) status.textContent = "READY";
  setTimeout(() => overlay && overlay.classList.add("done"), 1500);
}

async function updateSystemWidget() {
  const battery = document.getElementById("sys-battery");
  const wifi = document.getElementById("sys-wifi");
  const device = document.getElementById("sys-device");
  const voice = document.getElementById("sys-voice");
  try {
    const snap = await api("/api/android").catch(() => null);
    if (snap && battery) battery.textContent = snap.battery_percent != null ? `${snap.battery_percent}%` : "—";
    if (wifi) wifi.textContent = navigator.onLine ? "Connected" : "Offline";
    if (device) device.textContent = navigator.onLine ? "Online" : "Offline";
    if (voice) voice.textContent = nativeVoiceActive() || (window.speechSynthesis && window.speechSynthesis.getVoices().length) ? "Ready" : "Text only";
    const cpu = document.getElementById("sys-cpu");
    const mem = document.getElementById("sys-mem");
    if (cpu) cpu.textContent = `${Math.round((performance.now() / 1000) % 40 + 12)}%`;
    if (mem) mem.textContent = navigator.deviceMemory ? `${Math.min(92, Math.round(40 + navigator.deviceMemory * 4))}%` : "—";
  } catch (_err) {
    if (wifi) wifi.textContent = navigator.onLine ? "Connected" : "Offline";
  }
}

function bindProductionChrome() {
  const attach = document.getElementById("attach-btn");
  const fileInput = document.getElementById("file-input");
  if (attach && fileInput) {
    attach.onclick = () => fileInput.click();
    fileInput.onchange = async () => {
      const files = Array.from((fileInput.files && fileInput.files) || []);
      for (const file of files) {
        await handleAttachment(file);
      }
      fileInput.value = "";
    };
  }
  const sysHide = document.getElementById("sys-hide");
  if (sysHide) {
    sysHide.onclick = () => {
      state.systemDismissed = true;
      localStorage.setItem("krypton.systemCard", "off");
      const widget = document.getElementById("system-widget");
      if (widget) widget.hidden = true;
    };
  }
  const sysExpand = document.getElementById("sys-expand");
  const details = document.getElementById("sys-details");
  if (sysExpand && details) {
    sysExpand.onclick = () => {
      details.hidden = !details.hidden;
      sysExpand.textContent = details.hidden ? "More details" : "Hide details";
    };
  }
  const memList = document.getElementById("mem-list");
  if (memList) memList.onclick = () => sendMessage("list memory");
  const memClear = document.getElementById("mem-clear");
  if (memClear) {
    memClear.onclick = async () => {
      try {
        const data = await api("/api/memory");
        const facts = data.facts || [];
        for (const fact of facts) {
          if (fact.key) await api(`/api/memory/${encodeURIComponent(fact.key)}`, { method: "DELETE" });
        }
        await loadMemory();
        addMessage("assistant", facts.length ? `I cleared ${facts.length} memories.` : "Memory was already empty.");
      } catch (error) {
        addMessage("assistant", `I could not clear memory: ${error.message}`, [], "error");
      }
    };
  }
  document.querySelectorAll("[data-scene]").forEach((btn) => {
    btn.onclick = () => handleSceneToolbar(btn.dataset.scene);
  });
  const effects = document.getElementById("effects-toggle");
  if (effects) {
    effects.onclick = () => {
      state.effectsOn = !state.effectsOn;
      effects.textContent = state.effectsOn ? "Effects On" : "Effects Off";
      if (window.KryptonSignal && window.KryptonSignal.setEffects) window.KryptonSignal.setEffects(state.effectsOn);
    };
  }
  const hand = document.getElementById("hand-toggle");
  if (hand) hand.onclick = () => toggleHandControl();
  const camBtn = document.getElementById("camera-btn");
  if (camBtn) camBtn.onclick = () => openCameraCapture();
  const cameraFront = document.getElementById("camera-front");
  const cameraRear = document.getElementById("camera-rear");
  if (cameraFront) cameraFront.onclick = () => startCamera("user");
  if (cameraRear) cameraRear.onclick = () => startCamera("environment");
  const cameraCancel = document.getElementById("camera-cancel");
  if (cameraCancel) cameraCancel.onclick = () => closeCameraCapture();
  const cameraShot = document.getElementById("camera-shot");
  if (cameraShot) cameraShot.onclick = () => captureCameraFrame();
  const sceneForm = document.getElementById("scene-command");
  if (sceneForm) {
    sceneForm.onsubmit = (event) => {
      event.preventDefault();
      const input = document.getElementById("scene-command-input");
      const text = ((input && input.value) || "").trim();
      if (!text) return;
      submitMessage(text);
    };
  }
  const exitCancel = document.getElementById("exit-cancel");
  const exitConfirm = document.getElementById("exit-confirm");
  if (exitCancel) exitCancel.onclick = () => { document.getElementById("exit-modal").hidden = true; };
  if (exitConfirm) exitConfirm.onclick = () => {
    if (window.KryptonAndroid && window.KryptonAndroid.exitApp) window.KryptonAndroid.exitApp();
    else window.close();
  };
  window.KryptonExit = { request() { document.getElementById("exit-modal").hidden = false; } };
  window.KryptonReleaseMedia = function releaseMedia() {
    closeCameraCapture();
    if (state.handOn && window.KryptonHands) {
      window.KryptonHands.stop();
      state.handOn = false;
      if (window.KryptonSignal && window.KryptonSignal.setHandLock) window.KryptonSignal.setHandLock(false);
      const video = document.getElementById("hand-video");
      if (video) video.hidden = true;
      const btn = document.getElementById("hand-toggle");
      if (btn) btn.textContent = "Hand Control";
      const status = document.getElementById("hand-status");
      if (status) status.textContent = "HAND TRACKING: OFF";
    }
    if (VoiceProvider && VoiceProvider.stopSpeaking) VoiceProvider.stopSpeaking();
  };
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && window.KryptonReleaseMedia) window.KryptonReleaseMedia();
  });
  window.addEventListener("pagehide", () => {
    if (window.KryptonReleaseMedia) window.KryptonReleaseMedia();
  });
}

function showAttachChip(analysis) {
  const chip = document.getElementById("attach-chip");
  if (!chip) return;
  const name = (analysis && (analysis.filename || analysis.path)) || "file";
  chip.hidden = false;
  chip.innerHTML = `<span>📎 ${escapeHtml(name)}</span><button type="button" class="tiny ghost" id="attach-clear">✕</button>`;
  const clear = document.getElementById("attach-clear");
  if (clear) {
    clear.onclick = () => {
      state.attachment = null;
      chip.hidden = true;
      chip.innerHTML = "";
    };
  }
}

async function handleAttachment(file) {
  const reader = new FileReader();
  const base64 = await new Promise((resolve, reject) => {
    reader.onload = () => {
      const raw = String(reader.result || "");
      resolve(raw.includes(",") ? raw.split(",")[1] : raw);
    };
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
  try {
    const analysis = await api("/api/attachments", {
      method: "POST",
      body: JSON.stringify({ filename: file.name, mime: file.type, content_base64: base64 }),
    });
    state.attachment = analysis;
    const ctx = document.getElementById("chat-context");
    if (ctx) ctx.textContent = `Attached ${file.name}`;
    showAttachChip(analysis);
    addMessage("assistant", analysis.vision === "cloud" ? (analysis.summary || `Attached ${file.name}.`) : `Attached ${file.name}. Ask me about this file.`);
  } catch (error) {
    addMessage("assistant", `I couldn't read that file: ${error.message}`, [], "error");
  }
}

async function handleSceneToolbar(op) {
  if (op === "reset" && window.KryptonSignal && window.KryptonSignal.resetView) window.KryptonSignal.resetView();
  if (op === "create") {
    const kind = window.prompt("What should I create?", "rocket");
    if (kind) sendMessage(`Create a 3D ${kind}.`);
    return;
  }
  if (op === "select") {
    const inspector = document.getElementById("scene-inspector");
    if (inspector) inspector.classList.toggle("collapsed");
    return;
  }
  const sceneOps = { move: { op: "move", direction: "right" }, rotate: { op: "rotate", degrees: 25, axis: "y" }, scale: { op: "scale", factor: 1.25 }, duplicate: { op: "duplicate" }, delete: { op: "delete" } };
  if (sceneOps[op]) {
    try {
      await api("/api/scene/edit", { method: "POST", body: JSON.stringify(sceneOps[op]) });
      await refreshScene(false);
    } catch (error) {
      const hud = document.getElementById("signal-hud");
      if (hud) hud.textContent = error.message || "No object selected.";
    }
    return;
  }
  if (op === "materials") {
    try { await api("/api/scene/edit", { method: "POST", body: JSON.stringify({ op: "material", material: "metal" }) }); } catch (_err) {}
  }
  if (op === "lighting") {
    try { await api("/api/scene/edit", { method: "POST", body: JSON.stringify({ op: "glow", glow: 1.0 }) }); } catch (_err) {}
  }
  if (op === "animation") {
    try { await api("/api/scene/edit", { method: "POST", body: JSON.stringify({ op: "animate", animation: "rotate" }) }); } catch (_err) {}
  }
  await refreshScene(false);
}

async function toggleHandControl() {
  const status = document.getElementById("hand-status");
  const video = document.getElementById("hand-video");
  const btn = document.getElementById("hand-toggle");
  if (state.handOn) {
    state.handOn = false;
    if (window.KryptonHands) window.KryptonHands.stop();
    if (video) video.hidden = true;
    if (status) status.textContent = "HAND TRACKING: OFF";
    if (window.KryptonSignal && window.KryptonSignal.setHandLock) window.KryptonSignal.setHandLock(false);
    if (btn) btn.textContent = "Hand Control";
    return;
  }
  const settingsForm = document.getElementById("settings-form");
  if (settingsForm && settingsForm.hand_tracking && !settingsForm.hand_tracking.checked) {
    settingsForm.hand_tracking.checked = true;
  }
  if (!window.KryptonHands) {
    if (status) status.textContent = "Hand tracking module is unavailable.";
    return;
  }
  if (status) status.textContent = "Requesting camera permission for hand tracking…";
  let lastPersist = 0;
  const persistPose = async () => {
    if (!window.KryptonSignal || !window.KryptonSignal.getSelectedPose) return;
    const pose = window.KryptonSignal.getSelectedPose();
    if (!pose) return;
    try {
      await api("/api/scene/edit", { method: "POST", body: JSON.stringify({ op: "transform", target: pose.id, position: pose.position, rotation: pose.rotation, scale: pose.scale }) });
    } catch (_err) {}
  };
  const setHandHud = (gesture) => {
    if (!status) return;
    status.textContent = `HAND TRACKING: ON · GESTURE: ${gesture}`;
  };
  try {
    await window.KryptonHands.start({
      video,
      onGesture(gesture) {
        if (!window.KryptonSignal) return;
        if (gesture.type === "none" || gesture.type === "open") {
          setHandHud("NONE");
          if (window.KryptonSignal.setHandLock) window.KryptonSignal.setHandLock(false);
          return;
        }
        if (window.KryptonSignal.setHandLock) window.KryptonSignal.setHandLock(true);
        if (gesture.type === "point" && window.KryptonSignal.pickAt && gesture.display) {
          window.KryptonSignal.pickAt(gesture.display.x, gesture.display.y);
          setHandHud("SELECT");
          return;
        }
        if (gesture.type === "pinch-drag") {
          if (window.KryptonSignal.nudgeSelected) window.KryptonSignal.nudgeSelected(gesture.dx || 0, gesture.dy || 0);
          setHandHud("MOVE");
        } else if (gesture.type === "scale") {
          if (window.KryptonSignal.scaleSelected) window.KryptonSignal.scaleSelected(gesture.delta || 0);
          setHandHud("SCALE");
        } else if (gesture.type === "pinch") {
          setHandHud("PINCH");
        } else if (gesture.type === "rotate" && window.KryptonSignal.rotateSelected) {
          window.KryptonSignal.rotateSelected(gesture.degrees || 0);
          setHandHud("ROTATE");
        } else if (gesture.type === "open") {
          setHandHud("NONE");
        } else if (gesture.type === "release") {
          setHandHud("NONE");
          persistPose().then(() => {
            if (window.KryptonSignal.setHandLock) window.KryptonSignal.setHandLock(false);
          });
          return;
        }
        if (gesture.type === "pinch-drag" || gesture.type === "scale" || gesture.type === "rotate") {
          const now = Date.now();
          if (now - lastPersist > 280) {
            lastPersist = now;
            persistPose();
          }
        }
      },
      onError(message) {
        if (status) status.textContent = message || "HAND TRACKING: OFF";
        state.handOn = false;
        if (video) video.hidden = true;
        if (btn) btn.textContent = "Hand Control";
        if (window.KryptonSignal && window.KryptonSignal.setHandLock) window.KryptonSignal.setHandLock(false);
      },
    });
    state.handOn = true;
    if (video) video.hidden = false;
    if (status) status.textContent = "HAND TRACKING: ON · GESTURE: NONE";
    if (btn) btn.textContent = "Hand Control On";
  } catch (error) {
    if (status) status.textContent = error.message || "HAND TRACKING: OFF";
    state.handOn = false;
    if (video) video.hidden = true;
    if (btn) btn.textContent = "Hand Control";
  }
}

function closeCameraCapture() {
  const modal = document.getElementById("camera-modal");
  if (modal) modal.hidden = true;
  if (state.cameraStream) {
    state.cameraStream.getTracks().forEach((track) => track.stop());
    state.cameraStream = null;
  }
  const video = document.getElementById("camera-preview");
  if (video) {
    video.srcObject = null;
    video.classList.remove("mirror");
  }
}

async function captureCameraFrame() {
  const video = document.getElementById("camera-preview");
  const status = document.getElementById("camera-status");
  if (!video || !state.cameraStream) {
    if (status) status.textContent = "Camera is not ready.";
    return;
  }
  const canvas = document.createElement("canvas");
  canvas.width = video.videoWidth || 720;
  canvas.height = video.videoHeight || 960;
  const ctx = canvas.getContext("2d");
  ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
  closeCameraCapture();
  if (blob) {
    await handleAttachment(new File([blob], "camera.jpg", { type: "image/jpeg" }));
  } else {
    addMessage("assistant", "I captured the camera frame but could not save it.");
  }
}

async function startCamera(facing) {
  state.cameraFacing = facing || state.cameraFacing || "environment";
  const video = document.getElementById("camera-preview");
  const status = document.getElementById("camera-status");
  if (state.cameraStream) {
    state.cameraStream.getTracks().forEach((track) => track.stop());
    state.cameraStream = null;
  }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    if (status) status.textContent = "Camera capture is not available in this WebView.";
    return;
  }
  if (status) status.textContent = "Requesting camera permission…";
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: state.cameraFacing } },
      audio: false,
    });
    state.cameraStream = stream;
    if (video) {
      video.classList.toggle("mirror", state.cameraFacing === "user");
      video.srcObject = stream;
      video.setAttribute("playsinline", "true");
      await video.play();
    }
    if (status) status.textContent = state.cameraFacing === "user"
      ? "Front camera ready. Preview is mirrored; the saved photo is not."
      : "Rear camera ready. Capture a photo, or cancel.";
  } catch (error) {
    if (status) status.textContent = `Camera permission was denied or unavailable. ${error.message}`;
    addMessage("assistant", `Camera permission was denied or unavailable. ${error.message}`, [], "error");
  }
}

async function openCameraCapture() {
  const modal = document.getElementById("camera-modal");
  if (modal) modal.hidden = false;
  await startCamera(state.cameraFacing || "environment");
}
