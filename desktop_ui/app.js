/* Custom AI Desktop Companion — Desktop App UI Controller */

const TAB_META = {
  dashboard: ["Dashboard", "Live desktop companion control center"],
  character: ["Character Manager", "Import, select, and configure your character"],
  ai: ["AI Provider Settings", "Hybrid Local (Ollama) + Cloud (OpenRouter)"],
  voice: ["Voice Settings", "Push-to-talk, Faster-Whisper STT & TTS"],
  memory: ["Memory Manager", "Persistent SQLite memory controls"],
  history: ["Conversation History", "Saved sessions & search"],
  personality: ["Personality Editor", "Hot-reloadable config/identity.txt"],
  wallpaper: ["Wallpaper Engine", "Lightweight desktop renderer settings"],
  startup: ["Startup & App", "Local server & launch configuration"],
  diagnostics: ["Diagnostics & Logs", "Live health, WebSocket events & logs"],
};

const state = {
  settings: null,
  secrets: null,
  identity: null,
  status: null,
  rawIdentityMode: false,
  memories: [],
  editingMemoryId: null,
  conversations: [],
  activeConversationId: null,
  activeConversation: null,
  characters: [],
  previewCharacterId: null,
  previewState: "idle",
  spriteTimer: null,
  ws: null,
  wsReconnectTimer: null,
  wsEvents: [],
};

const $ = (id) => document.getElementById(id);

function escapeHtml(text) {
  return String(text ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function showToast(message, isError = false) {
  const container = $("toastContainer");
  const el = document.createElement("div");
  el.className = `toast${isError ? " error" : ""}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

async function apiFetch(url, options = {}) {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || `HTTP ${resp.status}`);
  }
  return data;
}

/* Navigation */
function switchTab(tabId) {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabId);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${tabId}`);
  });
  const [title, sub] = TAB_META[tabId] || ["Companion", ""];
  $("pageTitle").textContent = title;
  $("pageSubtitle").textContent = sub;

  if (tabId === "diagnostics") {
    loadDiagnostics();
  } else if (tabId === "startup") {
    loadStartupStatus();
  } else if (tabId === "character") {
    loadCharacters();
  } else if (tabId === "memory") {
    loadMemories();
  } else if (tabId === "history") {
    loadConversations();
  } else if (tabId === "ai") {
    loadAiProviderStatus();
  } else if (tabId === "voice") {
    loadVoiceDevices();
  }
}

/* WebSocket */
function connectWebSocket() {
  if (state.ws && (state.ws.readyState === WebSocket.OPEN || state.ws.readyState === WebSocket.CONNECTING)) {
    return;
  }
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  const wsUrl = `${proto}://${window.location.host}/ws`;
  const ws = new WebSocket(wsUrl);
  state.ws = ws;

  ws.onopen = () => {
    $("wsStatusPill").className = "ws-pill connected";
    $("wsStatusText").textContent = "Backend Connected";
    appendWsEvent("WS connected");
  };

  ws.onmessage = (event) => {
    try {
      const msg = JSON.parse(event.data);
      appendWsEvent(`${msg.type}: ${JSON.stringify(msg.data || {})}`);
      if (msg.type === "state_sync" || msg.type === "state_changed") {
        updateStateBadge(msg.data.companion_state || "idle");
        if (msg.data.character_name) {
          $("sidebarCharName").textContent = msg.data.character_name;
          $("dashCharName").textContent = msg.data.character_name;
        }
        if (msg.data.ws_clients !== undefined) {
          $("dashWsClients").textContent = `${msg.data.ws_clients} WS client(s)`;
        }
      } else if (msg.type === "identity_updated") {
        loadIdentity();
      } else if (msg.type === "settings_updated") {
        loadSettings();
      } else if (msg.type === "character_changed") {
        loadSettings();
        loadCharacters();
      } else if (msg.type === "voice_transcript") {
        appendDashBubble("user", "YOU (VOICE)", msg.data.text || "");
      } else if (msg.type === "chat_reply" && msg.data.reply) {
        if (msg.data.user_message && state.lastQuickUserMsg !== msg.data.user_message) {
          // Avoid duplicating if sent from Quick Chat itself, but show if triggered via F8 hotkey
          appendDashBubble("assistant", `COMPANION (${msg.data.provider || "ai"})`, msg.data.reply);
        }
      }
    } catch (_) {
      // Ignore malformed frame
    }
  };

  ws.onclose = () => {
    $("wsStatusPill").className = "ws-pill disconnected";
    $("wsStatusText").textContent = "Reconnecting...";
    appendWsEvent("WS disconnected — retrying in 2s");
    clearTimeout(state.wsReconnectTimer);
    state.wsReconnectTimer = setTimeout(connectWebSocket, 2000);
  };
}

function appendWsEvent(text) {
  const ts = new Date().toLocaleTimeString();
  state.wsEvents.push(`[${ts}] ${text}`);
  if (state.wsEvents.length > 60) state.wsEvents.shift();
  const box = $("wsEventLog");
  if (box) box.textContent = state.wsEvents.join("\n");
}

function updateStateBadge(companionState) {
  const badge = $("companionStateBadge");
  badge.className = `state-badge state-${companionState}`;
  badge.textContent = companionState.toUpperCase();
}

/* Data Loaders */
async function loadSettings() {
  const data = await apiFetch("/api/settings");
  state.settings = data.settings;
  state.secrets = data.secrets;
  populateSettingsUI();
}

async function loadIdentity() {
  const data = await apiFetch("/api/identity");
  state.identity = data;
  populateIdentityUI();
}

async function loadStatus() {
  const data = await apiFetch("/api/status");
  state.status = data;
  $("dashUptime").textContent = `${Math.floor(data.runtime.uptime_seconds)}s`;
  $("dashWsClients").textContent = `${data.runtime.ws_clients} WS client(s)`;
  updateStateBadge(data.runtime.companion_state);
}

async function loadDiagnostics() {
  const [statusData, logsData] = await Promise.all([
    apiFetch("/api/status"),
    apiFetch("/api/logs?limit=150"),
  ]);
  $("diagStatusBox").textContent = JSON.stringify(statusData, null, 2);

  const filter = $("logFilterSelect").value;
  const lines = logsData.entries
    .filter((entry) => filter === "ALL" || entry.level === filter)
    .map((entry) => `${entry.timestamp} | ${entry.level.padEnd(7)} | ${entry.logger} | ${entry.message}`);
  $("backendLogsBox").textContent = lines.length ? lines.join("\n") : "No matching log entries.";
}

async function refreshAll() {
  try {
    await Promise.all([loadSettings(), loadIdentity(), loadStatus()]);
  } catch (err) {
    showToast(`Failed to refresh: ${err.message}`, true);
  }
}

/* Populate UI */
function populateSettingsUI() {
  const s = state.settings;
  if (!s) return;

  // Dashboard & Character
  $("dashAiMode").textContent = s.ai.mode.toUpperCase();
  $("dashAiModel").textContent = s.ai.mode === "cloud" ? s.ai.openrouter.model : s.ai.ollama.model;
  $("dashPttKey").textContent = s.voice.push_to_talk_key;
  $("dashCharId").textContent = `id: ${s.character.active_character_id}`;

  // AI
  $("aiModeSelect").value = s.ai.mode;
  $("ollamaUrlInput").value = s.ai.ollama.base_url;
  $("ollamaModelInput").value = s.ai.ollama.model;
  $("openrouterModelInput").value = s.ai.openrouter.model;
  $("aiTempInput").value = s.ai.temperature;
  $("aiTempVal").textContent = s.ai.temperature;
  $("aiMaxTokensInput").value = s.ai.max_tokens;
  if ($("aiWebSearchCheck")) $("aiWebSearchCheck").checked = s.ai.web_search_enabled !== false;
  if ($("dashRelationshipSelect")) $("dashRelationshipSelect").value = s.ai.relationship_mode || "friend";
  if ($("dashHumorSelect")) $("dashHumorSelect").value = s.ai.humor_style || "funny";
  if ($("personaModeSelect")) $("personaModeSelect").value = s.ai.relationship_mode || "friend";
  if ($("humorStyleSelect")) $("humorStyleSelect").value = s.ai.humor_style || "funny";
  if ($("cleanFilterCheck")) $("cleanFilterCheck").checked = s.ai.clean_language_filter !== false;

  const sec = state.secrets || {};
  if (sec.openrouter_configured) {
    const envNote = sec.openrouter_source === "environment"
      ? `<br><small class="muted">Using Windows OPENROUTER_API_KEY env var. Paste a new key below to override it if invalid.</small>`
      : "";
    $("secretStatusBox").innerHTML = `<strong>Configured</strong> — Masked key: <code>${escapeHtml(sec.openrouter_masked)}</code> (source: ${escapeHtml(sec.openrouter_source)})${envNote}`;
  } else {
    $("secretStatusBox").innerHTML = `<strong>Not configured</strong> — Add an OpenRouter API key to enable cloud fallback or cloud mode.`;
  }

  // Voice
  $("voiceEnabledCheck").checked = s.voice.enabled;
  $("voiceVadCheck").checked = s.voice.vad_enabled;
  $("pttKeyInput").value = s.voice.push_to_talk_key;
  $("stopKeyInput").value = s.voice.stop_speaking_key;
  $("voiceLangSelect").value = s.voice.language;
  if ($("dashLangSelect")) $("dashLangSelect").value = s.voice.language;
  $("sttModelSelect").value = s.voice.stt_model;
  $("ttsEngineSelect").value = s.voice.tts_engine;
  $("ttsRateInput").value = s.voice.tts_rate;
  $("ttsRateVal").textContent = s.voice.tts_rate;
  $("ttsPitchInput").value = s.voice.tts_pitch ?? 0;
  $("ttsPitchVal").textContent = s.voice.tts_pitch ?? 0;
  $("ttsVolInput").value = s.voice.tts_volume;
  $("ttsVolVal").textContent = s.voice.tts_volume;

  // Memory
  $("autoMemoryCheck").checked = s.memory.auto_memory_enabled;
  $("maxMemoriesInput").value = s.memory.max_retrieved_memories;

  // Wallpaper
  $("wpChatOverlayCheck").checked = s.wallpaper.show_chat_overlay;
  $("wpChatPositionSelect").value = s.wallpaper.chat_position || "bottom-left";
  $("wpChatOpacityInput").value = s.wallpaper.chat_opacity ?? 0.78;
  $("wpChatOpacityVal").textContent = s.wallpaper.chat_opacity ?? 0.78;
  $("wpVfxEnabledCheck").checked = s.wallpaper.vfx_enabled !== false;
  $("wpStatusBadgeCheck").checked = s.wallpaper.show_status_badge;
  $("wpFpsInput").value = s.wallpaper.fps_limit;

  // Startup
  $("serverHostInput").value = s.server.host;
  $("serverPortInput").value = s.server.port;
  $("logLevelSelect").value = s.server.log_level;
}

function populateIdentityUI() {
  if (!state.identity) return;
  const p = state.identity.profile;

  $("sidebarCharName").textContent = p.character_name;
  $("dashCharName").textContent = p.character_name;

  $("idCharName").value = p.character_name || "";
  $("idPersonality").value = p.personality || "";
  $("idSpeakingStyle").value = p.speaking_style || "";
  $("idBehavior").value = p.behavior || "";
  $("idIntroduction").value = p.introduction || "";
  $("idTopics").value = p.favorite_topics || "";
  $("idRelationship").value = p.user_relationship || "";
  $("idCustom").value = p.custom_instructions || "";
  $("idRawText").value = p.raw_text || "";
  $("systemPromptPreview").textContent = state.identity.system_prompt_preview || "";
}

function buildIdentityTextFromForm() {
  return `# Companion Identity Configuration
# Edit from the Desktop App or config/identity.txt

[Character Name]
${$("idCharName").value.trim() || "Companion"}

[Personality]
${$("idPersonality").value.trim()}

[Speaking Style]
${$("idSpeakingStyle").value.trim()}

[Behavior]
${$("idBehavior").value.trim()}

[Introduction]
${$("idIntroduction").value.trim()}

[Favorite Topics]
${$("idTopics").value.trim()}

[User Relationship]
${$("idRelationship").value.trim()}

[Custom Instructions]
${$("idCustom").value.trim()}
`;
}

async function saveSettingsPatch(patch, successMsg) {
  try {
    const res = await apiFetch("/api/settings", {
      method: "PUT",
      body: JSON.stringify(patch),
    });
    state.settings = res.settings;
    state.secrets = res.secrets;
    populateSettingsUI();
    showToast(successMsg);
  } catch (err) {
    showToast(err.message, true);
  }
}

/* Event Bindings */
function bindEvents() {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  document.querySelectorAll("[data-jump]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.jump));
  });

  document.querySelectorAll(".state-trigger").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (state.ws && state.ws.readyState === WebSocket.OPEN) {
        state.ws.send(JSON.stringify({
          type: "set_state",
          state: btn.dataset.state,
          message: `Triggered from Desktop App (${btn.dataset.state})`,
        }));
      } else {
        showToast("WebSocket is not connected yet.", true);
      }
    });
  });

  document.querySelectorAll(".emotion-trigger").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (state.ws && state.ws.readyState === WebSocket.OPEN) {
        state.ws.send(JSON.stringify({
          type: "set_emotion",
          emotion: btn.dataset.emotion,
        }));
      } else {
        showToast("WebSocket is not connected yet.", true);
      }
    });
  });

  $("refreshAllBtn").addEventListener("click", () => refreshAll().then(() => showToast("Refreshed")));

  $("refreshCharactersBtn").addEventListener("click", loadCharacters);
  $("importCharFormat").addEventListener("change", () => {
    $("importSpriteFields").classList.toggle("hidden", $("importCharFormat").value !== "sprite_sheet");
  });
  $("editCharScale").addEventListener("input", () => {
    $("editCharScaleVal").textContent = $("editCharScale").value;
    updatePreviewTransform();
  });
  $("editCharPosX").addEventListener("input", () => { $("editCharPosXVal").textContent = $("editCharPosX").value; });
  $("editCharPosY").addEventListener("input", () => { $("editCharPosYVal").textContent = $("editCharPosY").value; });
  $("editCharTransparent").addEventListener("change", () => {
    $("charPreviewStage").classList.toggle("opaque-bg", !$("editCharTransparent").checked);
  });

  document.querySelectorAll(".char-preview-state").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.previewState = btn.dataset.pstate;
      renderCharacterPreviewStage();
    });
  });

  $("saveCharConfigBtn").addEventListener("click", savePreviewCharacterConfig);
  $("activatePreviewCharBtn").addEventListener("click", async () => {
    const id = state.previewCharacterId || "default";
    await activateCharacterById(id, $("syncIdentityOnActivate").checked);
  });
  $("importCharBtn").addEventListener("click", importNewCharacter);

  $("aiTempInput").addEventListener("input", () => { $("aiTempVal").textContent = $("aiTempInput").value; });
  $("ttsRateInput").addEventListener("input", () => { $("ttsRateVal").textContent = $("ttsRateInput").value; });
  $("ttsPitchInput").addEventListener("input", () => { $("ttsPitchVal").textContent = $("ttsPitchInput").value; });
  $("ttsVolInput").addEventListener("input", () => { $("ttsVolVal").textContent = $("ttsVolInput").value; });

  $("saveAiSettingsBtn").addEventListener("click", () => {
    const ollamaModel = $("ollamaModelInput").value.trim();
    const orModel = $("openrouterModelInput").value.trim();
    if (!ollamaModel) return showToast("Ollama Local Model cannot be empty.", true);
    if (!orModel) return showToast("OpenRouter Cloud Model cannot be empty.", true);
    saveSettingsPatch({
      ai: {
        mode: $("aiModeSelect").value,
        temperature: parseFloat($("aiTempInput").value),
        max_tokens: parseInt($("aiMaxTokensInput").value, 10),
        web_search_enabled: $("aiWebSearchCheck") ? $("aiWebSearchCheck").checked : true,
        ollama: {
          base_url: $("ollamaUrlInput").value.trim(),
          model: ollamaModel,
        },
        openrouter: {
          model: orModel,
        },
      },
    }, "AI settings saved");
  });

  $("saveSecretBtn").addEventListener("click", async () => {
    const key = $("openrouterKeyInput").value.trim();
    if (!key) return showToast("Please enter an API key first.", true);
    try {
      const res = await apiFetch("/api/secrets/openrouter", {
        method: "POST",
        body: JSON.stringify({ api_key: key }),
      });
      state.secrets = res.secrets;
      $("openrouterKeyInput").value = "";
      populateSettingsUI();
      showToast("OpenRouter API key saved securely");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("deleteSecretBtn").addEventListener("click", async () => {
    try {
      const res = await apiFetch("/api/secrets/openrouter", { method: "DELETE" });
      state.secrets = res.secrets;
      populateSettingsUI();
      await loadAiProviderStatus();
      showToast("Stored OpenRouter API key cleared");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("testSecretBtn").addEventListener("click", async () => {
    try {
      const res = await apiFetch("/api/ai/openrouter/test");
      showToast(res.message, !res.valid);
      $("openrouterStatusText").textContent = res.message;
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("checkProvidersBtn").addEventListener("click", loadAiProviderStatus);

  $("useOllamaModelBtn").addEventListener("click", () => {
    const selected = $("ollamaDetectedSelect").value;
    if (!selected) return showToast("No detected Ollama model selected.", true);
    $("ollamaModelInput").value = selected;
    showToast(`Selected '${selected}' — click Save AI Settings to apply`);
  });

  $("useOpenrouterPresetBtn").addEventListener("click", () => {
    $("openrouterModelInput").value = $("openrouterPresetSelect").value;
    showToast("Selected OpenRouter preset — click Save AI Settings to apply");
  });

  $("dashChatSendBtn").addEventListener("click", sendQuickChat);
  $("dashChatInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") sendQuickChat();
  });
  $("dashLangSelect").addEventListener("change", () => {
    saveSettingsPatch({ voice: { language: $("dashLangSelect").value } }, `Language set to ${$("dashLangSelect").value}`);
  });
  $("dashRelationshipSelect").addEventListener("change", () => {
    saveSettingsPatch(
      { ai: { relationship_mode: $("dashRelationshipSelect").value } },
      `Vibe set to ${$("dashRelationshipSelect").value}`
    );
  });
  $("dashHumorSelect").addEventListener("change", () => {
    saveSettingsPatch(
      { ai: { humor_style: $("dashHumorSelect").value } },
      `Humor set to ${$("dashHumorSelect").value}`
    );
  });
  $("savePersonaVibeBtn").addEventListener("click", () => {
    saveSettingsPatch(
      {
        ai: {
          relationship_mode: $("personaModeSelect").value,
          humor_style: $("humorStyleSelect").value,
          clean_language_filter: $("cleanFilterCheck").checked,
        },
      },
      "Companion relationship & humor updated!"
    );
  });

  $("saveVoiceBtn").addEventListener("click", async () => {
    const inVal = $("voiceInputDeviceSelect").value;
    const outVal = $("voiceOutputDeviceSelect").value;
    await saveSettingsPatch({
      voice: {
        enabled: $("voiceEnabledCheck").checked,
        vad_enabled: $("voiceVadCheck").checked,
        push_to_talk_key: $("pttKeyInput").value.trim() || "F8",
        stop_speaking_key: $("stopKeyInput").value.trim() || "F9",
        language: $("voiceLangSelect").value,
        stt_model: $("sttModelSelect").value,
        tts_engine: $("ttsEngineSelect").value,
        tts_voice: $("ttsVoiceSelect").value,
        tts_rate: parseInt($("ttsRateInput").value, 10),
        tts_pitch: parseInt($("ttsPitchInput").value, 10) || 0,
        tts_volume: parseFloat($("ttsVolInput").value),
        input_device: inVal === "" ? null : parseInt(inVal, 10),
        output_device: outVal === "" ? null : parseInt(outVal, 10),
      },
    }, "Voice settings saved");
    await loadVoiceDevices();
  });

  $("presetCuteOfflineBtn").addEventListener("click", async () => {
    await saveSettingsPatch({
      voice: { tts_engine: "kokoro", tts_voice: "af_bella", tts_rate: 175, tts_pitch: 0 },
    }, "Applied Adult Female Offline Neural (Bella)!");
    await loadVoiceDevices();
  });

  $("presetCuteOnlineBtn").addEventListener("click", async () => {
    await saveSettingsPatch({
      voice: { tts_engine: "edge-tts", tts_voice: "en-US-AvaNeural", tts_rate: 175, tts_pitch: 0 },
    }, "Applied Adult Female Online Neural (Ava)!");
    await loadVoiceDevices();
  });

  $("presetCalmVoiceBtn").addEventListener("click", async () => {
    await saveSettingsPatch({
      voice: { tts_engine: "edge-tts", tts_voice: "bn-BD-NabanitaNeural", tts_rate: 175, tts_pitch: 0, language: "bn" },
    }, "Applied Bangla Female Neural (Nabanita)!");
    await loadVoiceDevices();
  });

  $("refreshVoiceDevicesBtn").addEventListener("click", loadVoiceDevices);
  $("ttsEngineSelect").addEventListener("change", async () => {
    await saveSettingsPatch({ voice: { tts_engine: $("ttsEngineSelect").value, tts_voice: "" } }, "TTS engine updated");
    await loadVoiceDevices();
  });

  $("testTtsBtn").addEventListener("click", async () => {
    try {
      const charName = state.identity?.profile?.character_name || "Companion";
      await apiFetch("/api/voice/speak", {
        method: "POST",
        body: JSON.stringify({ text: `Hello! I am ${charName}. Your voice output is working.` }),
      });
    } catch (err) {
      showToast(err.message, true);
    }
  });

  const stopVoiceHandler = async () => {
    try {
      await apiFetch("/api/voice/stop", { method: "POST" });
      showToast("Voice playback stopped");
    } catch (err) {
      showToast(err.message, true);
    }
  };
  $("stopTtsBtn").addEventListener("click", stopVoiceHandler);
  $("dashStopVoiceBtn").addEventListener("click", stopVoiceHandler);

  bindHoldToTalk($("dashPttBtn"));
  bindHoldToTalk($("voicePttTestBtn"));

  $("saveMemorySettingsBtn").addEventListener("click", () => {
    saveSettingsPatch({
      memory: {
        auto_memory_enabled: $("autoMemoryCheck").checked,
        max_retrieved_memories: parseInt($("maxMemoriesInput").value, 10),
      },
    }, "Memory settings saved");
  });

  $("addMemoryBtn").addEventListener("click", async () => {
    const content = $("newMemoryContent").value.trim();
    if (!content) return showToast("Enter memory text first.", true);
    try {
      await apiFetch("/api/memories", {
        method: "POST",
        body: JSON.stringify({
          content,
          category: $("newMemoryCategory").value,
          importance: parseInt($("newMemoryImportance").value, 10) || 3,
        }),
      });
      $("newMemoryContent").value = "";
      await loadMemories();
      showToast("Memory saved");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("runMemoryCmdBtn").addEventListener("click", async () => {
    const text = $("memoryCmdInput").value.trim();
    if (!text) return showToast("Enter a command first.", true);
    try {
      const res = await apiFetch("/api/memories/command", {
        method: "POST",
        body: JSON.stringify({ text }),
      });
      const out = $("memoryCmdOutput");
      out.classList.remove("hidden");
      out.textContent = JSON.stringify(res, null, 2);
      await loadMemories();
      showToast(res.matched ? res.message : "No memory command detected");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("testRetrieveBtn").addEventListener("click", async () => {
    const query = $("memoryCmdInput").value.trim();
    if (!query) return showToast("Enter a query to test retrieval.", true);
    try {
      const res = await apiFetch("/api/memories/retrieve", {
        method: "POST",
        body: JSON.stringify({ query }),
      });
      const out = $("memoryCmdOutput");
      out.classList.remove("hidden");
      out.textContent = res.formatted || "No matching memories found for this query.";
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("memorySearchInput").addEventListener("input", loadMemories);
  $("memoryCatFilter").addEventListener("change", loadMemories);

  $("exportMemoriesBtn").addEventListener("click", () => {
    window.location.href = "/api/memories/export";
  });

  $("clearMemoriesBtn").addEventListener("click", async () => {
    if (!window.confirm("Delete ALL saved long-term memories? This cannot be undone.")) return;
    try {
      const res = await apiFetch("/api/memories/clear", {
        method: "POST",
        body: JSON.stringify({ confirm: true }),
      });
      await loadMemories();
      showToast(`Cleared ${res.deleted_count} memories`);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("convSearchInput").addEventListener("input", loadConversations);

  $("newConvBtn").addEventListener("click", async () => {
    try {
      const res = await apiFetch("/api/conversations", {
        method: "POST",
        body: JSON.stringify({ title: "New Conversation" }),
      });
      state.activeConversationId = res.conversation.id;
      await loadConversations();
      await selectConversation(res.conversation.id);
      showToast("Created new conversation");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("clearConvsBtn").addEventListener("click", async () => {
    if (!window.confirm("Delete ALL conversation history? This cannot be undone.")) return;
    try {
      const res = await apiFetch("/api/conversations/clear", {
        method: "POST",
        body: JSON.stringify({ confirm: true }),
      });
      state.activeConversationId = null;
      state.activeConversation = null;
      await loadConversations();
      renderConversationDetail();
      showToast(`Cleared ${res.deleted_count} conversations`);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("toggleRawIdentityBtn").addEventListener("click", () => {
    state.rawIdentityMode = !state.rawIdentityMode;
    $("structuredIdentityForm").classList.toggle("hidden", state.rawIdentityMode);
    $("rawIdentityForm").classList.toggle("hidden", !state.rawIdentityMode);
    $("toggleRawIdentityBtn").textContent = state.rawIdentityMode ? "Switch to Form Editor" : "Switch to Raw Editor";
    if (state.rawIdentityMode) {
      $("idRawText").value = buildIdentityTextFromForm();
    }
  });

  $("reloadIdentityBtn").addEventListener("click", async () => {
    try {
      const res = await apiFetch("/api/identity/reload", { method: "POST" });
      state.identity = res;
      populateIdentityUI();
      showToast("Identity reloaded from disk");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("saveIdentityBtn").addEventListener("click", async () => {
    const raw = state.rawIdentityMode ? $("idRawText").value : buildIdentityTextFromForm();
    try {
      const res = await apiFetch("/api/identity", {
        method: "PUT",
        body: JSON.stringify({ raw_text: raw }),
      });
      state.identity = res;
      populateIdentityUI();
      showToast("Identity saved & hot-reloaded");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("wpChatOpacityInput").addEventListener("input", () => {
    $("wpChatOpacityVal").textContent = $("wpChatOpacityInput").value;
  });

  $("saveWallpaperBtn").addEventListener("click", () => {
    saveSettingsPatch({
      wallpaper: {
        show_chat_overlay: $("wpChatOverlayCheck").checked,
        chat_position: $("wpChatPositionSelect").value,
        chat_opacity: parseFloat($("wpChatOpacityInput").value),
        vfx_enabled: $("wpVfxEnabledCheck").checked,
        show_status_badge: $("wpStatusBadgeCheck").checked,
        fps_limit: parseInt($("wpFpsInput").value, 10),
      },
    }, "Wallpaper settings applied live!");
  });

  $("openWallpaperPreviewBtn").addEventListener("click", () => {
    window.open("/wallpaper/", "_blank", "width=1100,height=680");
  });

  $("saveStartupBtn").addEventListener("click", () => {
    saveSettingsPatch({
      server: {
        port: parseInt($("serverPortInput").value, 10),
        log_level: $("logLevelSelect").value,
      },
    }, "App settings saved");
  });

  $("refreshDiagBtn").addEventListener("click", loadDiagnostics);
  $("runFullDiagBtn").addEventListener("click", runFullDiagnostics);
  $("saveWinStartupBtn").addEventListener("click", saveStartupStatus);
  $("uninstallAppBtn").addEventListener("click", uninstallCompanionApp);
  $("refreshLogsBtn").addEventListener("click", loadDiagnostics);
  $("logFilterSelect").addEventListener("change", loadDiagnostics);

  $("quitAppBtn").addEventListener("click", async () => {
    try {
      await apiFetch("/api/system/shutdown", { method: "POST" });
      showToast("Backend shutting down...");
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

document.addEventListener("DOMContentLoaded", async () => {
  bindEvents();
  await refreshAll();
  connectWebSocket();
});

/* Phase 2: Memory Manager & Conversation History */
async function loadMemories() {
  const q = encodeURIComponent($("memorySearchInput")?.value.trim() || "");
  const cat = encodeURIComponent($("memoryCatFilter")?.value || "all");
  try {
    const data = await apiFetch(`/api/memories?q=${q}&category=${cat}`);
    state.memories = data.memories || [];
    $("memoryCountLabel").textContent = String(data.count || 0);
    renderMemories();
  } catch (err) {
    showToast(`Failed to load memories: ${err.message}`, true);
  }
}

function renderMemories() {
  const list = $("memoryList");
  if (!state.memories.length) {
    list.innerHTML = `<div class="muted">No saved memories match your filter.</div>`;
    return;
  }

  list.innerHTML = state.memories
    .map((m) => {
      const isEditing = state.editingMemoryId === m.id;
      const created = (m.created_at || "").slice(0, 19).replace("T", " ");
      if (isEditing) {
        return `
          <div class="memory-item" data-mem-id="${m.id}">
            <div class="form-group">
              <textarea id="editMemText-${m.id}" rows="2">${escapeHtml(m.content)}</textarea>
            </div>
            <div class="btn-row">
              <select id="editMemCat-${m.id}" class="compact-select">
                ${["manual", "preference", "project", "instruction", "fact", "personal"]
                  .map((c) => `<option value="${c}" ${m.category === c ? "selected" : ""}>${c}</option>`)
                  .join("")}
              </select>
              <input type="number" id="editMemImp-${m.id}" min="1" max="5" value="${m.importance}" class="compact-input" style="width:80px!important" />
              <button class="btn btn-primary btn-sm" data-mem-save="${m.id}">Save</button>
              <button class="btn btn-ghost btn-sm" data-mem-cancel="${m.id}">Cancel</button>
            </div>
          </div>`;
      }
      return `
        <div class="memory-item" data-mem-id="${m.id}">
          <div class="memory-meta">
            <div class="memory-tags">
              <span class="badge badge-info">${escapeHtml(m.category)}</span>
              <span class="badge badge-soon">${escapeHtml(m.source)}</span>
              <span>Importance: ${m.importance}/5</span>
              <span>• ${escapeHtml(created)} UTC</span>
            </div>
            <div class="btn-row">
              <button class="btn btn-ghost btn-sm" data-mem-edit="${m.id}">Edit</button>
              <button class="btn btn-danger-outline btn-sm" data-mem-del="${m.id}">Delete</button>
            </div>
          </div>
          <div class="memory-content">${escapeHtml(m.content)}</div>
        </div>`;
    })
    .join("");

  list.querySelectorAll("[data-mem-edit]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.editingMemoryId = parseInt(btn.dataset.memEdit, 10);
      renderMemories();
    });
  });

  list.querySelectorAll("[data-mem-cancel]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.editingMemoryId = null;
      renderMemories();
    });
  });

  list.querySelectorAll("[data-mem-save]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = parseInt(btn.dataset.memSave, 10);
      try {
        await apiFetch(`/api/memories/${id}`, {
          method: "PUT",
          body: JSON.stringify({
            content: $(`editMemText-${id}`).value.trim(),
            category: $(`editMemCat-${id}`).value,
            importance: parseInt($(`editMemImp-${id}`).value, 10) || 3,
          }),
        });
        state.editingMemoryId = null;
        await loadMemories();
        showToast("Memory updated");
      } catch (err) {
        showToast(err.message, true);
      }
    });
  });

  list.querySelectorAll("[data-mem-del]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = parseInt(btn.dataset.memDel, 10);
      try {
        await apiFetch(`/api/memories/${id}`, { method: "DELETE" });
        await loadMemories();
        showToast("Memory deleted");
      } catch (err) {
        showToast(err.message, true);
      }
    });
  });
}

async function loadConversations() {
  const q = encodeURIComponent($("convSearchInput")?.value.trim() || "");
  try {
    const data = await apiFetch(`/api/conversations?q=${q}`);
    state.conversations = data.conversations || [];
    $("convCountLabel").textContent = String(data.count || 0);
    renderConversationList();
  } catch (err) {
    showToast(`Failed to load conversations: ${err.message}`, true);
  }
}

function renderConversationList() {
  const list = $("convList");
  if (!state.conversations.length) {
    list.innerHTML = `<div class="muted">No conversations saved yet.</div>`;
    return;
  }

  list.innerHTML = state.conversations
    .map((c) => {
      const active = state.activeConversationId === c.id ? " active" : "";
      const updated = (c.updated_at || "").slice(0, 16).replace("T", " ");
      return `
        <div class="conv-item${active}" data-conv-id="${c.id}">
          <div class="conv-item-title">${escapeHtml(c.title)}</div>
          <div class="conv-item-meta">
            <span>${c.message_count || 0} msg(s) • ${escapeHtml(updated)}</span>
            <button class="btn btn-danger-outline btn-sm" data-conv-del="${c.id}">Del</button>
          </div>
        </div>`;
    })
    .join("");

  list.querySelectorAll("[data-conv-id]").forEach((card) => {
    card.addEventListener("click", (e) => {
      if (e.target.closest("[data-conv-del]")) return;
      selectConversation(parseInt(card.dataset.convId, 10));
    });
  });

  list.querySelectorAll("[data-conv-del]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const id = parseInt(btn.dataset.convDel, 10);
      try {
        await apiFetch(`/api/conversations/${id}`, { method: "DELETE" });
        if (state.activeConversationId === id) {
          state.activeConversationId = null;
          state.activeConversation = null;
        }
        await loadConversations();
        renderConversationDetail();
        showToast("Conversation deleted");
      } catch (err) {
        showToast(err.message, true);
      }
    });
  });
}

async function selectConversation(id) {
  try {
    const data = await apiFetch(`/api/conversations/${id}`);
    state.activeConversationId = id;
    state.activeConversation = data.conversation;
    renderConversationList();
    renderConversationDetail();
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderConversationDetail() {
  const pane = $("convDetail");
  const conv = state.activeConversation;
  if (!conv) {
    pane.innerHTML = `
      <div class="empty-state">
        <h3>Select or create a conversation</h3>
        <p class="muted">Messages are saved in SQLite and survive app restarts and AI model switches.</p>
      </div>`;
    return;
  }

  const msgsHtml = (conv.messages || []).length
    ? conv.messages
        .map((m) => {
          const ts = (m.created_at || "").slice(11, 19);
          const tag = m.provider ? ` (${escapeHtml(m.provider)})` : "";
          return `
            <div class="msg-bubble ${escapeHtml(m.role)}">
              <div class="msg-header">
                <strong>${escapeHtml(m.role.toUpperCase())}${tag}</strong>
                <span>${escapeHtml(ts)} UTC</span>
              </div>
              <div>${escapeHtml(m.content)}</div>
            </div>`;
        })
        .join("")
    : `<div class="muted">No messages in this conversation yet.</div>`;

  pane.innerHTML = `
    <div class="input-inline">
      <input type="text" id="convRenameInput" value="${escapeHtml(conv.title)}" />
      <button class="btn btn-secondary btn-sm" id="convRenameBtn">Rename</button>
    </div>
    <div class="msg-scroll" id="convMsgScroll">${msgsHtml}</div>
    <div class="input-inline">
      <input type="text" id="convNoteInput" placeholder="Chat with your AI companion..." />
      <button class="btn btn-primary btn-sm" id="convSendNoteBtn">Send</button>
    </div>`;

  $("convRenameBtn").addEventListener("click", async () => {
    const title = $("convRenameInput").value.trim();
    if (!title) return;
    try {
      const res = await apiFetch(`/api/conversations/${conv.id}`, {
        method: "PUT",
        body: JSON.stringify({ title }),
      });
      state.activeConversation = res.conversation;
      await loadConversations();
      showToast("Conversation renamed");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  const submitConvChat = async () => {
    const inputEl = $("convNoteInput");
    const content = inputEl.value.trim();
    if (!content) return;
    const btn = $("convSendNoteBtn");
    btn.disabled = true;
    btn.textContent = "Thinking...";
    try {
      const res = await apiFetch("/api/chat", {
        method: "POST",
        body: JSON.stringify({ message: content, conversation_id: conv.id }),
      });
      inputEl.value = "";
      await selectConversation(conv.id);
      await loadConversations();
      const extra = res.fallback_used ? ` (fallback from local)` : "";
      showToast(`Answered via ${res.provider}${extra}`);
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "Send";
    }
  };

  $("convSendNoteBtn").addEventListener("click", submitConvChat);
  $("convNoteInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") submitConvChat();
  });
}

/* Phase 3: Hybrid AI Provider Status & Dashboard Quick Chat */
async function loadAiProviderStatus() {
  try {
    const data = await apiFetch("/api/ai/status");
    const ol = data.ollama || {};
    if (ol.running) {
      const modelState = ol.selected_model_available
        ? `Model '${ol.selected_model}' ready.`
        : (ol.error || `Model '${ol.selected_model}' not found.`);
      $("ollamaStatusText").textContent = `ONLINE at ${ol.base_url}. ${modelState}`;
    } else {
      $("ollamaStatusText").textContent = `OFFLINE — ${ol.error || "Ollama not detected."}`;
    }

    const sel = $("ollamaDetectedSelect");
    const models = ol.models || [];
    if (models.length) {
      sel.innerHTML = models
        .map((m) => `<option value="${escapeHtml(m)}" ${m === ol.selected_model ? "selected" : ""}>${escapeHtml(m)}</option>`)
        .join("");
    } else {
      sel.innerHTML = `<option value="">(No local models detected)</option>`;
    }

    const orInfo = data.openrouter || {};
    $("openrouterStatusText").textContent = orInfo.configured
      ? `READY — Cloud model: ${orInfo.selected_model}`
      : `NOT CONFIGURED — Add an OpenRouter API key above to enable cloud mode/fallback.`;
  } catch (err) {
    showToast(`Failed to check providers: ${err.message}`, true);
  }
}

async function sendQuickChat() {
  const input = $("dashChatInput");
  const text = input.value.trim();
  if (!text) return;
  const btn = $("dashChatSendBtn");

  state.lastQuickUserMsg = text;
  appendDashBubble("user", "YOU", text);
  input.value = "";
  btn.disabled = true;
  btn.textContent = "Thinking...";

  try {
    const res = await apiFetch("/api/chat", {
      method: "POST",
      body: JSON.stringify({
        message: text,
        conversation_id: state.activeConversationId,
      }),
    });
    state.activeConversationId = res.conversation_id;
    const badgeText = res.fallback_used
      ? `${res.provider.toUpperCase()} (FALLBACK)`
      : `${res.provider.toUpperCase()}${res.web_search_used ? " + WEB" : ""}`;
    $("dashChatProviderBadge").textContent = badgeText;
    const webTag = res.web_search_used ? " + Web" : "";
    appendDashBubble("assistant", `COMPANION (${res.provider} / ${res.model}${webTag})`, res.reply);
    if (res.auto_saved_memories && res.auto_saved_memories.length) {
      showToast(`Auto-remembered ${res.auto_saved_memories.length} fact(s)`);
    }
  } catch (err) {
    appendDashBubble("error", "ERROR", err.message);
    showToast(err.message, true);
  } finally {
    state.lastQuickUserMsg = null;
    btn.disabled = false;
    btn.textContent = "Send";
  }
}

function appendDashBubble(kind, headerText, bodyText) {
  const log = $("dashChatLog");
  if (!log) return;
  if (log.querySelector(".muted")) {
    log.innerHTML = "";
  }
  const styleAttr = kind === "error" ? ' style="border-color:var(--danger);color:var(--danger)"' : "";
  const cls = kind === "error" ? "" : ` ${kind}`;
  log.insertAdjacentHTML(
    "beforeend",
    `<div class="msg-bubble${cls}"${styleAttr}><div class="msg-header"><strong>${escapeHtml(headerText)}</strong></div><div>${escapeHtml(bodyText)}</div></div>`
  );
  log.scrollTop = log.scrollHeight;
}

/* Phase 4: Voice Devices & Hold-to-Talk */
async function loadVoiceDevices() {
  try {
    const [devData, statusData] = await Promise.all([
      apiFetch("/api/voice/devices"),
      apiFetch("/api/voice/status"),
    ]);
    const s = state.settings?.voice || {};

    const inSel = $("voiceInputDeviceSelect");
    inSel.innerHTML = `<option value="">System Default Microphone</option>` + (devData.inputs || [])
      .map((d) => `<option value="${d.index}">${escapeHtml(d.name)}${d.is_default ? " (Default)" : ""}</option>`)
      .join("");
    if (s.input_device !== null && s.input_device !== undefined) {
      inSel.value = String(s.input_device);
    }

    const outSel = $("voiceOutputDeviceSelect");
    outSel.innerHTML = `<option value="">System Default Speaker</option>` + (devData.outputs || [])
      .map((d) => `<option value="${d.index}">${escapeHtml(d.name)}${d.is_default ? " (Default)" : ""}</option>`)
      .join("");
    if (s.output_device !== null && s.output_device !== undefined) {
      outSel.value = String(s.output_device);
    }

    const voiceSel = $("ttsVoiceSelect");
    voiceSel.innerHTML = `<option value="">Default Voice</option>` + (devData.voices || [])
      .map((v) => `<option value="${escapeHtml(v.id)}">${escapeHtml(v.name)}</option>`)
      .join("");
    if (s.tts_voice) {
      voiceSel.value = s.tts_voice;
    }

    const hk = statusData.hotkeys_active ? "Active" : "Inactive";
    $("voiceStatusLine").textContent =
      `Global Hotkeys: ${hk} | Hold '${statusData.push_to_talk_key}' to talk, press '${statusData.stop_speaking_key}' to stop | STT: ${statusData.stt_model} (CPU int8)`;
  } catch (err) {
    showToast(`Failed to load audio devices: ${err.message}`, true);
  }
}

function bindHoldToTalk(btn) {
  if (!btn) return;
  let holding = false;

  const startHold = async (e) => {
    e.preventDefault();
    if (holding) return;
    holding = true;
    btn.textContent = "Listening...";
    try {
      await apiFetch("/api/voice/ptt/start", { method: "POST" });
    } catch (err) {
      holding = false;
      btn.textContent = "Hold to Talk";
      showToast(err.message, true);
    }
  };

  const endHold = async () => {
    if (!holding) return;
    holding = false;
    btn.textContent = "Processing...";
    try {
      const res = await apiFetch("/api/voice/ptt/stop", {
        method: "POST",
        body: JSON.stringify({ conversation_id: state.activeConversationId, speak_reply: true }),
      });
      if (res.chat?.conversation_id) {
        state.activeConversationId = res.chat.conversation_id;
      }
      if (res.skipped_reason) {
        showToast("No speech detected");
      }
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.textContent = "Hold to Talk";
    }
  };

  btn.addEventListener("mousedown", startHold);
  btn.addEventListener("touchstart", startHold);
  btn.addEventListener("mouseup", endHold);
  btn.addEventListener("mouseleave", endHold);
  btn.addEventListener("touchend", endHold);
}

/* Phase 5: Character Customization Manager */
async function loadCharacters() {
  try {
    const data = await apiFetch("/api/characters");
    state.characters = data.characters || [];
    $("charCountLabel").textContent = String(data.count || 0);
    if (!state.previewCharacterId || !state.characters.some((c) => c.id === state.previewCharacterId)) {
      state.previewCharacterId = data.active_character_id || "default";
    }
    renderCharacterGallery(data.active_character_id);
    selectCharacterForPreview(state.previewCharacterId);
  } catch (err) {
    showToast(`Failed to load characters: ${err.message}`, true);
  }
}

function renderCharacterGallery(activeId) {
  const grid = $("charGallery");
  if (!state.characters.length) {
    grid.innerHTML = `<div class="muted">No characters found.</div>`;
    return;
  }

  grid.innerHTML = state.characters
    .map((c) => {
      const isActive = c.id === activeId;
      const isSelected = c.id === state.previewCharacterId;
      const cls = `char-card${isActive ? " active-char" : ""}${isSelected ? " selected-char" : ""}`;
      const delBtn = c.id !== "default"
        ? `<button class="btn btn-danger-outline btn-sm" data-char-del="${escapeHtml(c.id)}">Del</button>`
        : "";
      return `
        <div class="${cls}" data-char-card="${escapeHtml(c.id)}">
          <div class="char-thumb">
            <img src="${escapeHtml(c.preview_url)}" alt="${escapeHtml(c.name)}" />
          </div>
          <div>
            <strong>${escapeHtml(c.name)}</strong>
            <div class="muted" style="font-size:11.5px;">${escapeHtml(c.id)} • ${escapeHtml(c.resolved_format)}${isActive ? " • ACTIVE" : ""}</div>
          </div>
          <div class="btn-row">
            <button class="btn btn-ghost btn-sm" data-char-preview="${escapeHtml(c.id)}">Preview</button>
            <button class="btn btn-primary btn-sm" data-char-activate="${escapeHtml(c.id)}">${isActive ? "Active" : "Use"}</button>
            ${delBtn}
          </div>
        </div>`;
    })
    .join("");

  grid.querySelectorAll("[data-char-preview]").forEach((btn) => {
    btn.addEventListener("click", () => {
      selectCharacterForPreview(btn.dataset.charPreview);
      renderCharacterGallery(state.settings?.character?.active_character_id || "default");
    });
  });

  grid.querySelectorAll("[data-char-activate]").forEach((btn) => {
    btn.addEventListener("click", () => activateCharacterById(btn.dataset.charActivate, $("syncIdentityOnActivate").checked));
  });

  grid.querySelectorAll("[data-char-del]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.dataset.charDel;
      if (!window.confirm(`Delete character '${id}' and its assets?`)) return;
      try {
        await apiFetch(`/api/characters/${encodeURIComponent(id)}`, { method: "DELETE" });
        await loadCharacters();
        showToast(`Deleted character '${id}'`);
      } catch (err) {
        showToast(err.message, true);
      }
    });
  });
}

function selectCharacterForPreview(charId) {
  const charObj = state.characters.find((c) => c.id === charId) || state.characters[0];
  if (!charObj) return;
  state.previewCharacterId = charObj.id;

  $("previewCharName").textContent = charObj.name;
  $("previewFormatBadge").textContent = (charObj.resolved_format || "image").toUpperCase();
  $("editCharName").value = charObj.name || "";
  $("editCharPersonality").value = charObj.personality || "";
  $("editCharScale").value = charObj.scale ?? 1.0;
  $("editCharScaleVal").textContent = charObj.scale ?? 1.0;
  $("editCharPosX").value = charObj.position_x ?? 82;
  $("editCharPosXVal").textContent = charObj.position_x ?? 82;
  $("editCharPosY").value = charObj.position_y ?? 78;
  $("editCharPosYVal").textContent = charObj.position_y ?? 78;
  $("editCharTransparent").checked = charObj.background_transparent !== false;
  $("charPreviewStage").classList.toggle("opaque-bg", !$("editCharTransparent").checked);

  const warnBox = $("charPreviewWarning");
  if (charObj.warnings && charObj.warnings.length) {
    warnBox.classList.remove("hidden");
    warnBox.textContent = charObj.warnings.join(" ");
  } else {
    warnBox.classList.add("hidden");
    warnBox.textContent = "";
  }

  renderCharacterPreviewStage();
}

function updatePreviewTransform() {
  const scale = parseFloat($("editCharScale").value) || 1.0;
  $("charPreviewSpriteWrap").style.transform = `scale(${scale})`;
}

function renderCharacterPreviewStage() {
  clearInterval(state.spriteTimer);
  state.spriteTimer = null;

  const charObj = state.characters.find((c) => c.id === state.previewCharacterId);
  if (!charObj) return;

  const pState = state.previewState || "idle";
  const url = (charObj.state_urls && charObj.state_urls[pState]) || charObj.preview_url;
  const img = $("charPreviewImg");
  const canvas = $("charPreviewCanvas");
  const wrap = $("charPreviewSpriteWrap");

  $("charPreviewStateTag").textContent = pState.toUpperCase();
  wrap.className = `char-stage-sprite anim-${pState}`;
  updatePreviewTransform();

  if (charObj.resolved_format === "sprite_sheet" && !charObj.fallback_active) {
    img.classList.add("hidden");
    canvas.classList.remove("hidden");
    const sheet = new Image();
    sheet.onload = () => {
      const cols = Math.max(1, charObj.sprite_sheet?.cols || 4);
      const rows = Math.max(1, charObj.sprite_sheet?.rows || 1);
      const fps = Math.max(1, charObj.sprite_sheet?.fps || 8);
      const fw = sheet.width / cols;
      const fh = sheet.height / rows;
      const total = cols * rows;
      let frame = 0;
      const ctx = canvas.getContext("2d");
      const draw = () => {
        const col = frame % cols;
        const row = Math.floor(frame / cols);
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        const ratio = Math.min(canvas.width / fw, canvas.height / fh);
        const dw = fw * ratio;
        const dh = fh * ratio;
        ctx.drawImage(sheet, col * fw, row * fh, fw, fh, (canvas.width - dw) / 2, (canvas.height - dh) / 2, dw, dh);
        frame = (frame + 1) % total;
      };
      draw();
      state.spriteTimer = setInterval(draw, 1000 / fps);
    };
    sheet.src = url;
  } else {
    canvas.classList.add("hidden");
    img.classList.remove("hidden");
    img.src = url;
  }
}

async function savePreviewCharacterConfig() {
  const id = state.previewCharacterId;
  if (!id) return;
  try {
    await apiFetch(`/api/characters/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify({
        name: $("editCharName").value.trim() || id,
        personality: $("editCharPersonality").value.trim(),
        scale: parseFloat($("editCharScale").value),
        position_x: parseFloat($("editCharPosX").value),
        position_y: parseFloat($("editCharPosY").value),
        background_transparent: $("editCharTransparent").checked,
      }),
    });
    await loadCharacters();
    showToast(`Saved settings for '${id}'`);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function activateCharacterById(charId, syncIdentity = false) {
  try {
    await apiFetch(`/api/characters/${encodeURIComponent(charId)}/activate`, {
      method: "POST",
      body: JSON.stringify({ sync_identity: Boolean(syncIdentity) }),
    });
    state.previewCharacterId = charId;
    await Promise.all([loadSettings(), loadIdentity(), loadCharacters()]);
    showToast(`Active character switched to '${charId}'`);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function importNewCharacter() {
  const name = $("importCharName").value.trim();
  const idleInput = $("importIdleFile");
  if (!name) return showToast("Enter a character name first.", true);
  if (!idleInput.files || !idleInput.files[0]) return showToast("Select a main/idle file first.", true);

  const form = new FormData();
  form.append("name", name);
  form.append("personality", $("importCharPersonality").value.trim());
  form.append("format_hint", $("importCharFormat").value);
  form.append("background_transparent", $("importCharTransparent").checked ? "true" : "false");
  form.append("sprite_cols", $("importSpriteCols").value || "4");
  form.append("sprite_rows", $("importSpriteRows").value || "1");
  form.append("sprite_fps", $("importSpriteFps").value || "8");
  form.append("idle_file", idleInput.files[0]);

  if ($("importListenFile").files[0]) form.append("listening_file", $("importListenFile").files[0]);
  if ($("importThinkFile").files[0]) form.append("thinking_file", $("importThinkFile").files[0]);
  if ($("importSpeakFile").files[0]) form.append("speaking_file", $("importSpeakFile").files[0]);

  const btn = $("importCharBtn");
  btn.disabled = true;
  btn.textContent = "Importing...";
  try {
    const resp = await fetch("/api/characters/import", { method: "POST", body: form });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);

    state.previewCharacterId = data.character.id;
    $("importCharName").value = "";
    idleInput.value = "";
    $("importListenFile").value = "";
    $("importThinkFile").value = "";
    $("importSpeakFile").value = "";
    await loadCharacters();
    showToast(`Imported '${data.character.name}' — preview it on the left before applying!`);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Import & Preview Character";
  }
}

/* Phase 8: Windows Startup & Full Diagnostics */
async function loadStartupStatus() {
  try {
    const data = await apiFetch("/api/system/startup");
    $("winStartupCheck").checked = Boolean(data.enabled);
    $("winStartupPath").textContent = `Startup script: ${data.startup_script}`;
  } catch (err) {
    showToast(`Startup status error: ${err.message}`, true);
  }
}

async function saveStartupStatus() {
  try {
    const enabled = $("winStartupCheck").checked;
    const data = await apiFetch("/api/system/startup", {
      method: "POST",
      body: JSON.stringify({ enabled }),
    });
    $("winStartupCheck").checked = Boolean(data.enabled);
    showToast(enabled ? "Windows startup enabled" : "Windows startup disabled");
  } catch (err) {
    showToast(err.message, true);
  }
}

async function uninstallCompanionApp() {
  const removeData = $("uninstallRemoveDataCheck").checked;
  const warning = removeData
    ? "Uninstall AuraDesk AI and DELETE all saved memories, database, settings, and API keys? This cannot be undone."
    : "Uninstall AuraDesk AI (.venv, logs, startup entry)? Your saved memories and config files will be kept.";
  if (!confirm(warning)) return;

  try {
    await apiFetch("/api/system/uninstall", {
      method: "POST",
      body: JSON.stringify({
        confirm: true,
        remove_user_data: removeData,
        launch_uninstaller: true,
      }),
    });
    showToast("Uninstalling AuraDesk AI in background — you can close this window.");
  } catch (err) {
    showToast(err.message, true);
  }
}

async function runFullDiagnostics() {
  const box = $("diagStatusBox");
  box.textContent = "Running diagnostics across SQLite, Ollama, audio devices, characters, and wallpaper...";
  try {
    const report = await apiFetch("/api/diagnostics/report");
    box.textContent = JSON.stringify(report, null, 2);
    showToast(report.overall_ok ? "Diagnostics passed" : "Diagnostics found issues", !report.overall_ok);
  } catch (err) {
    box.textContent = `Diagnostics error: ${err.message}`;
    showToast(err.message, true);
  }
}
