/* Custom AI Desktop Companion — Wallpaper Engine VFX & Lip-Sync Renderer (No secrets) */

const wpState = {
  backendOrigin:
    window.location.protocol === "file:" || !["8765"].includes(window.location.port)
      ? "http://127.0.0.1:8765"
      : window.location.origin,
  companionState: "idle",
  emotion: "neutral",
  emotionTimer: null,
  character: null,
  preloadedUrls: new Map(),
  showChatOverlay: true,
  chatPosition: "bottom-left",
  chatOpacity: 0.78,
  showStatusBadge: true,
  vfxEnabled: true,
  fpsLimit: 30,
  paused: false,
  ws: null,
  reconnectDelayMs: 1000,
  reconnectTimer: null,
  spriteTimer: null,
  lastVfxTick: 0,
  vfxParticles: [],
  vfxPhase: 0,
  // Real-time word/syllable lip-sync state
  speechActive: false,
  speechStartMs: 0,
  speechFps: 20,
  speechEnvelope: [],
  liveSpeechAmp: 0,
  currentLipStage: "closed",
};

const FALLBACK_SVG_DATA_URI =
  "data:image/svg+xml;utf8," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 260 260" width="260" height="260">' +
      '<circle cx="130" cy="130" r="96" fill="#0b1326" stroke="#22d3ee" stroke-width="4"/>' +
      '<circle cx="108" cy="122" r="8" fill="#67e8f9"/>' +
      '<circle cx="152" cy="122" r="8" fill="#67e8f9"/>' +
      '<path d="M108 148 Q130 163 152 148" fill="none" stroke="#67e8f9" stroke-width="4" stroke-linecap="round"/>' +
      "</svg>"
  );

const VALID_CHAT_POSITIONS = new Set([
  "bottom-left",
  "bottom-right",
  "top-left",
  "top-right",
  "bottom-center",
]);

const $ = (id) => document.getElementById(id);

function sanitizeBackendUrl(raw) {
  try {
    const u = new URL(raw);
    if (u.hostname === "127.0.0.1" || u.hostname === "localhost" || u.hostname === "::1") {
      return u.origin;
    }
  } catch (_) {
    // Fallback to localhost
  }
  return "http://127.0.0.1:8765";
}

function resolveUrl(pathOrUrl) {
  if (!pathOrUrl) return "";
  if (pathOrUrl.startsWith("http://") || pathOrUrl.startsWith("https://")) {
    return pathOrUrl;
  }
  return `${wpState.backendOrigin}${pathOrUrl.startsWith("/") ? "" : "/"}${pathOrUrl}`;
}

function getWsUrl() {
  const origin = wpState.backendOrigin;
  return origin.replace(/^http:/i, "ws:").replace(/^https:/i, "wss:") + "/ws";
}

function preloadCharacterImages(manifest) {
  const urls = new Set();
  if (manifest.preview_url) urls.add(resolveUrl(manifest.preview_url));
  for (const u of Object.values(manifest.state_urls || {})) {
    if (u) urls.add(resolveUrl(u));
  }
  for (const u of Object.values(manifest.lip_sync_urls || {})) {
    if (u) urls.add(resolveUrl(u));
  }
  for (const u of Object.values(manifest.emotion_urls || {})) {
    if (u) urls.add(resolveUrl(u));
  }
  for (const full of urls) {
    if (!wpState.preloadedUrls.has(full)) {
      const img = new Image();
      img.src = full;
      wpState.preloadedUrls.set(full, img);
    }
  }
}

function appendChatLine(kind, text) {
  const box = $("chatMessages");
  const el = document.createElement("div");
  el.className = `msg-line ${kind}`;
  el.textContent = text;
  box.appendChild(el);
  while (box.children.length > 30) {
    box.removeChild(box.firstChild);
  }
  box.scrollTop = box.scrollHeight;
}

function applyWallpaperSettings(wp) {
  if (!wp) return;
  if (typeof wp.show_chat_overlay === "boolean") wpState.showChatOverlay = wp.show_chat_overlay;
  if (typeof wp.chat_position === "string" && VALID_CHAT_POSITIONS.has(wp.chat_position)) {
    wpState.chatPosition = wp.chat_position;
  }
  if (typeof wp.chat_opacity === "number") {
    wpState.chatOpacity = Math.max(0.2, Math.min(1.0, wp.chat_opacity));
  }
  if (typeof wp.show_status_badge === "boolean") wpState.showStatusBadge = wp.show_status_badge;
  if (typeof wp.vfx_enabled === "boolean") wpState.vfxEnabled = wp.vfx_enabled;
  if (typeof wp.fps_limit === "number") wpState.fpsLimit = wp.fps_limit;
  applyOverlayVisibility();
}

function applyOverlayVisibility() {
  const overlay = $("chatOverlay");
  overlay.classList.toggle("hidden", !wpState.showChatOverlay);
  for (const pos of VALID_CHAT_POSITIONS) {
    overlay.classList.toggle(`pos-${pos}`, pos === wpState.chatPosition);
  }
  document.documentElement.style.setProperty("--chat-opacity", String(wpState.chatOpacity));
  $("statusPill").classList.toggle("hidden", !wpState.showStatusBadge);
  document.body.classList.toggle("no-vfx", !wpState.vfxEnabled);
}

function applyCompanionState(newState, statusMsg) {
  const stateName = ["idle", "listening", "thinking", "speaking", "error"].includes(newState)
    ? newState
    : "idle";
  const changed = wpState.companionState !== stateName;
  wpState.companionState = stateName;

  if (stateName !== "speaking") {
    stopSpeechSync();
  }

  const pill = $("statusPill");
  pill.className = `status-pill state-${stateName}`;
  $("statusLabel").textContent = statusMsg ? statusMsg.toUpperCase() : stateName.toUpperCase();

  const frame = $("characterFrame");
  frame.classList.remove("state-idle", "state-listening", "state-thinking", "state-speaking", "state-error", "pose-pop");
  frame.classList.add(`state-${stateName}`);
  if (changed) {
    void frame.offsetWidth;
    frame.classList.add("pose-pop");
  }

  renderCharacterAsset();
}

function applyCharacterManifest(manifest) {
  if (!manifest) return;
  wpState.character = manifest;
  preloadCharacterImages(manifest);

  const anchor = $("characterAnchor");
  anchor.style.left = `${manifest.position_x ?? 82}%`;
  anchor.style.top = `${manifest.position_y ?? 78}%`;
  const scale = manifest.scale ?? 1.0;
  anchor.style.transform = `translate(-50%, -50%) scale(${scale})`;

  const frame = $("characterFrame");
  frame.classList.toggle("opaque-backing", manifest.background_transparent === false);

  if (manifest.name) {
    $("chatCharName").textContent = manifest.name;
  }

  renderCharacterAsset();
}

const EMOTION_LABELS = {
  laughing: "😂 Laughing",
  happy: "✨ Happy",
  love: "💗 Affectionate",
  surprised: "😮 Surprised",
  sad: "💙 Caring",
  angry: "💢 Playful",
};

function applyEmotion(emotion, autoResetMs = 5500) {
  const emo = (emotion || "neutral").toLowerCase();
  wpState.emotion = emo;
  clearTimeout(wpState.emotionTimer);
  wpState.emotionTimer = null;

  const frame = $("characterFrame");
  if (frame) {
    frame.classList.remove(
      "emotion-laughing",
      "emotion-happy",
      "emotion-love",
      "emotion-surprised",
      "emotion-sad",
      "emotion-angry"
    );
    if (emo !== "neutral") {
      frame.classList.add(`emotion-${emo}`);
    }
  }

  const badge = $("emotionBadge");
  if (badge) {
    badge.className = "emotion-badge";
    if (emo !== "neutral" && EMOTION_LABELS[emo]) {
      badge.textContent = EMOTION_LABELS[emo];
      badge.classList.add(`emo-${emo}`);
      badge.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
    }
  }

  if (emo !== "neutral" && autoResetMs > 0) {
    wpState.emotionTimer = setTimeout(() => {
      if (!wpState.speechActive) {
        applyEmotion("neutral", 0);
      }
    }, autoResetMs);
  }
  renderCharacterAsset();
}

function getCurrentImagePath() {
  const ch = wpState.character;
  if (!ch) return "";
  if (wpState.companionState === "speaking" && wpState.speechActive && ch.lip_sync_urls) {
    return ch.lip_sync_urls[wpState.currentLipStage] || ch.lip_sync_urls.open || ch.preview_url;
  }
  if (wpState.emotion !== "neutral" && ch.emotion_urls && ch.emotion_urls[wpState.emotion]) {
    return ch.emotion_urls[wpState.emotion];
  }
  const stateUrls = ch.state_urls || {};
  return stateUrls[wpState.companionState] || stateUrls.idle || ch.preview_url;
}

function renderCharacterAsset() {
  clearInterval(wpState.spriteTimer);
  wpState.spriteTimer = null;

  const ch = wpState.character;
  if (!ch) return;

  const img = $("characterImg");
  const canvas = $("characterCanvas");
  const fullUrl = resolveUrl(getCurrentImagePath());

  if (ch.resolved_format === "sprite_sheet" && !ch.fallback_active && fullUrl) {
    img.classList.add("hidden");
    canvas.classList.remove("hidden");
    const sheet = new Image();
    sheet.crossOrigin = "anonymous";
    sheet.onload = () => {
      const cols = Math.max(1, ch.sprite_sheet?.cols || 4);
      const rows = Math.max(1, ch.sprite_sheet?.rows || 1);
      const requestedFps = Math.max(1, ch.sprite_sheet?.fps || 8);
      const cappedFps = Math.min(requestedFps, wpState.fpsLimit || 30);
      const fw = sheet.width / cols;
      const fh = sheet.height / rows;
      const total = cols * rows;
      let frameIdx = 0;
      const ctx = canvas.getContext("2d");

      const drawFrame = () => {
        if (wpState.paused) return;
        const col = frameIdx % cols;
        const row = Math.floor(frameIdx / cols);
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        const ratio = Math.min(canvas.width / fw, canvas.height / fh);
        const dw = fw * ratio;
        const dh = fh * ratio;
        ctx.drawImage(sheet, col * fw, row * fh, fw, fh, (canvas.width - dw) / 2, (canvas.height - dh) / 2, dw, dh);
        frameIdx = (frameIdx + 1) % total;
      };
      drawFrame();
      wpState.spriteTimer = setInterval(drawFrame, 1000 / cappedFps);
    };
    sheet.src = fullUrl;
  } else {
    canvas.classList.add("hidden");
    img.classList.remove("hidden");
    img.onerror = () => {
      if (img.src !== FALLBACK_SVG_DATA_URI) {
        img.src = FALLBACK_SVG_DATA_URI;
      }
    };
    const targetSrc = fullUrl || FALLBACK_SVG_DATA_URI;
    if (img.src !== targetSrc) {
      img.src = targetSrc;
    }
  }
}

function startSpeechSync(data) {
  wpState.speechActive = true;
  wpState.speechStartMs = performance.now();
  wpState.speechFps = data.fps || 20;
  wpState.speechEnvelope = Array.isArray(data.envelope) ? data.envelope : [];
  wpState.currentLipStage = "closed";

  if (data.emotion) {
    applyEmotion(data.emotion, Math.max(4000, (data.duration_ms || 3000) + 1200));
  }
  const caption = $("speechCaption");
  if (caption && data.text) {
    caption.textContent = data.text;
    caption.classList.remove("hidden");
  }
}

function stopSpeechSync() {
  wpState.speechActive = false;
  wpState.liveSpeechAmp = 0;
  wpState.speechEnvelope = [];
  wpState.currentLipStage = "closed";
  const img = $("characterImg");
  if (img) img.style.transform = "";
  if (data.emotion) {
    applyEmotion(data.emotion, Math.max(4000, (data.duration_ms || 3000) + 1200));
  }
  const caption = $("speechCaption");
  if (caption) caption.classList.add("hidden");
}

function updateLipSyncFrame(nowMs) {
  if (!wpState.speechActive || !wpState.speechEnvelope.length) {
    wpState.liveSpeechAmp = 0;
    return;
  }
  const elapsedSec = Math.max(0, (nowMs - wpState.speechStartMs) / 1000);
  const idx = Math.floor(elapsedSec * wpState.speechFps);
  if (idx >= wpState.speechEnvelope.length) {
    stopSpeechSync();
    renderCharacterAsset();
    return;
  }

  const amp = Number(wpState.speechEnvelope[idx]) || 0;
  wpState.liveSpeechAmp = amp;

  const nextStage = amp < 0.14 ? "closed" : amp < 0.46 ? "mid" : "open";
  if (nextStage !== wpState.currentLipStage) {
    wpState.currentLipStage = nextStage;
    const ch = wpState.character;
    const img = $("characterImg");
    if (ch && ch.lip_sync_urls && img && ch.resolved_format !== "sprite_sheet") {
      const nextUrl = resolveUrl(ch.lip_sync_urls[nextStage] || ch.preview_url);
      if (nextUrl && img.src !== nextUrl) {
        img.src = nextUrl;
      }
    }
  }

  const img = $("characterImg");
  if (img) {
    img.style.transform = `translateY(${(-amp * 3.5).toFixed(2)}px) scale(${(1 + amp * 0.015).toFixed(4)})`;
  }
}

/* Lightweight FPS-Capped VFX Particle, Hologram & Audio-Reactive Halo Layer */
function initVfxParticles() {
  wpState.vfxParticles = [];
  for (let i = 0; i < 30; i++) {
    wpState.vfxParticles.push({
      angle: Math.random() * Math.PI * 2,
      radius: 40 + Math.random() * 170,
      yOffset: (Math.random() - 0.5) * 260,
      speed: 0.4 + Math.random() * 1.15,
      size: 1.5 + Math.random() * 3.2,
      alpha: 0.25 + Math.random() * 0.65,
      hueShift: Math.random() > 0.35 ? 0 : 1,
    });
  }
}

function startVfxLoop() {
  const canvas = $("vfxCanvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  initVfxParticles();

  const resize = () => {
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;
  };
  resize();
  window.addEventListener("resize", resize);

  const step = (ts) => {
    requestAnimationFrame(step);
    if (wpState.paused) return;

    // Update word-synced lip movement smoothly at display cadence
    updateLipSyncFrame(ts);

    if (!wpState.vfxEnabled) return;
    const minFrameMs = 1000 / Math.max(10, Math.min(60, wpState.fpsLimit || 30));
    if (ts - wpState.lastVfxTick < minFrameMs) return;
    wpState.lastVfxTick = ts;

    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    const ch = wpState.character || {};
    const cx = w * ((ch.position_x ?? 82) / 100);
    const cy = h * ((ch.position_y ?? 78) / 100);
    const sc = ch.scale ?? 1.0;
    const mode = wpState.companionState;
    const amp = wpState.liveSpeechAmp || 0;

    wpState.vfxPhase += mode === "speaking" ? 0.08 + amp * 0.05 : mode === "listening" ? 0.05 : 0.025;

    // 1. Holographic rotating ring behind character (reacts to speech amplitude!)
    const ringRadius = (mode === "speaking" ? 124 + amp * 26 : 122) * sc;
    ctx.save();
    ctx.translate(cx, cy + 12 * sc);
    ctx.rotate(wpState.vfxPhase * 0.35);
    ctx.strokeStyle =
      mode === "thinking"
        ? "rgba(251, 191, 36, 0.34)"
        : mode === "speaking"
          ? `rgba(167, 139, 250, ${(0.35 + amp * 0.45).toFixed(2)})`
          : "rgba(34, 211, 238, 0.32)";
    ctx.lineWidth = 2 + amp * 1.5;
    ctx.setLineDash([18, 12, 6, 12]);
    ctx.beginPath();
    ctx.arc(0, 0, ringRadius, 0, Math.PI * 2);
    ctx.stroke();

    // Listening / Speaking reactive outer pulse ring
    if (mode === "listening" || (mode === "speaking" && amp > 0.12)) {
      const pulse = (wpState.vfxPhase * 0.45) % 1;
      ctx.setLineDash([]);
      ctx.strokeStyle =
        mode === "listening"
          ? `rgba(34, 211, 238, ${0.55 * (1 - pulse)})`
          : `rgba(103, 232, 249, ${Math.min(0.85, (0.35 + amp * 0.6)) * (1 - pulse)})`;
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      ctx.arc(0, 0, (112 + pulse * (75 + amp * 35)) * sc, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.restore();

    // 2. Floating energy motes & sparkles
    const speedMult = mode === "speaking" ? 1.8 + amp * 1.8 : mode === "listening" ? 1.5 : 1.0;
    for (const p of wpState.vfxParticles) {
      p.yOffset -= p.speed * speedMult;
      p.angle += 0.008 * speedMult;
      if (p.yOffset < -175) {
        p.yOffset = 155;
        p.radius = 40 + Math.random() * 155;
      }
      const px = cx + Math.cos(p.angle) * p.radius * sc;
      const py = cy + p.yOffset * sc;

      ctx.fillStyle =
        wpState.emotion === "laughing"
          ? `rgba(251, 191, 36, ${Math.min(1, p.alpha + 0.15)})`
          : wpState.emotion === "love"
            ? `rgba(244, 114, 182, ${Math.min(1, p.alpha + 0.15)})`
            : mode === "thinking"
              ? `rgba(251, 191, 36, ${p.alpha})`
              : p.hueShift === 0
                ? `rgba(103, 232, 249, ${p.alpha})`
                : `rgba(167, 139, 250, ${p.alpha})`;
      ctx.beginPath();
      ctx.arc(px, py, p.size * sc, 0, Math.PI * 2);
      ctx.fill();
    }
  };
  requestAnimationFrame(step);
}

async function syncFromBackend() {
  try {
    const [charResp, settingsResp] = await Promise.all([
      fetch(resolveUrl("/api/characters/active")),
      fetch(resolveUrl("/api/settings")),
    ]);
    if (charResp.ok) {
      const charData = await charResp.json();
      applyCharacterManifest(charData.character);
    }
    if (settingsResp.ok) {
      const sData = await settingsResp.json();
      applyWallpaperSettings(sData.settings?.wallpaper);
    }
  } catch (_) {
    // Backend may still be starting; WS reconnect will trigger resync
  }
}

function connectWebSocket() {
  if (wpState.ws && (wpState.ws.readyState === WebSocket.OPEN || wpState.ws.readyState === WebSocket.CONNECTING)) {
    return;
  }
  const ws = new WebSocket(getWsUrl());
  wpState.ws = ws;

  ws.onopen = () => {
    wpState.reconnectDelayMs = 1000;
    $("connDot").className = "conn-dot online";
    syncFromBackend();
  };

  ws.onmessage = (event) => {
    try {
      const msg = JSON.parse(event.data);
      const data = msg.data || {};
      if (msg.type === "state_sync" || msg.type === "state_changed") {
        applyCompanionState(data.companion_state || "idle", data.status_message);
        if (data.emotion) applyEmotion(data.emotion, 4500);
        if (data.character_name) {
          $("chatCharName").textContent = data.character_name;
        }
        applyWallpaperSettings(data.wallpaper);
      } else if (msg.type === "emotion_changed") {
        applyEmotion(data.emotion || "neutral", 5500);
      } else if (msg.type === "speech_sync") {
        if (data.active) {
          startSpeechSync(data);
        } else {
          stopSpeechSync();
          renderCharacterAsset();
        }
      } else if (msg.type === "character_changed") {
        if (data.character) {
          applyCharacterManifest(data.character);
        } else {
          syncFromBackend();
        }
      } else if (msg.type === "identity_updated") {
        if (data.character_name) $("chatCharName").textContent = data.character_name;
      } else if (msg.type === "settings_updated") {
        applyWallpaperSettings(data.wallpaper);
      } else if (msg.type === "voice_transcript" && data.text) {
        appendChatLine("user", `You (voice): ${data.text}`);
      } else if (msg.type === "chat_reply" && data.reply) {
        if (data.emotion) applyEmotion(data.emotion, 5500);
        if (data.user_message) {
          appendChatLine("user", data.user_message);
        }
        appendChatLine("assistant", data.reply);
      }
    } catch (_) {
      // Ignore malformed frame
    }
  };

  ws.onclose = () => {
    $("connDot").className = "conn-dot offline";
    $("statusLabel").textContent = "RECONNECTING";
    stopSpeechSync();
    clearTimeout(wpState.reconnectTimer);
    const delay = wpState.reconnectDelayMs;
    wpState.reconnectDelayMs = Math.min(5000, Math.round(wpState.reconnectDelayMs * 1.5));
    wpState.reconnectTimer = setTimeout(connectWebSocket, delay);
  };
}

async function sendWallpaperChat() {
  const input = $("wpChatInput");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  try {
    const resp = await fetch(resolveUrl("/api/chat"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text }),
    });
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      appendChatLine("system", `Error: ${err.detail || resp.status}`);
    }
  } catch (err) {
    appendChatLine("system", `Backend unreachable: ${err.message}`);
  }
}

function bindWallpaperControls() {
  $("toggleChatCollapseBtn").addEventListener("click", () => {
    const overlay = $("chatOverlay");
    const collapsed = overlay.classList.toggle("collapsed");
    $("toggleChatCollapseBtn").textContent = collapsed ? "+" : "—";
  });

  $("wpSendBtn").addEventListener("click", sendWallpaperChat);
  $("wpChatInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") sendWallpaperChat();
  });

  const pttBtn = $("wpPttBtn");
  let holding = false;
  const startMic = async (e) => {
    e.preventDefault();
    if (holding) return;
    holding = true;
    pttBtn.textContent = "...";
    try {
      await fetch(resolveUrl("/api/voice/ptt/start"), { method: "POST" });
    } catch (_) {
      holding = false;
      pttBtn.textContent = "Mic";
    }
  };
  const stopMic = async () => {
    if (!holding) return;
    holding = false;
    pttBtn.textContent = "Mic";
    try {
      await fetch(resolveUrl("/api/voice/ptt/stop"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ speak_reply: true }),
      });
    } catch (_) {
      // Errors reported via WS state
    }
  };
  pttBtn.addEventListener("mousedown", startMic);
  pttBtn.addEventListener("touchstart", startMic);
  pttBtn.addEventListener("mouseup", stopMic);
  pttBtn.addEventListener("mouseleave", stopMic);
  pttBtn.addEventListener("touchend", stopMic);
}

/* Wallpaper Engine User Properties Integration */
window.wallpaperPropertyListener = {
  applyUserProperties(properties) {
    if (properties.backend_url && properties.backend_url.value) {
      const nextOrigin = sanitizeBackendUrl(properties.backend_url.value);
      if (nextOrigin !== wpState.backendOrigin) {
        wpState.backendOrigin = nextOrigin;
        if (wpState.ws) wpState.ws.close();
        connectWebSocket();
      }
    }
    if (properties.background_theme && properties.background_theme.value) {
      const theme = properties.background_theme.value;
      document.body.classList.remove("theme-aurora", "theme-obsidian", "theme-glass");
      document.body.classList.add(`theme-${theme}`);
    }
    if (properties.show_chat_overlay) {
      wpState.showChatOverlay = Boolean(properties.show_chat_overlay.value);
      applyOverlayVisibility();
    }
    if (properties.show_status_badge) {
      wpState.showStatusBadge = Boolean(properties.show_status_badge.value);
      applyOverlayVisibility();
    }
  },
  setPaused(isPaused) {
    wpState.paused = Boolean(isPaused);
    document.body.classList.toggle("paused", wpState.paused);
  },
};

document.addEventListener("DOMContentLoaded", () => {
  const img = $("characterImg");
  if (img && !img.getAttribute("src")) {
    img.src = FALLBACK_SVG_DATA_URI;
  }
  bindWallpaperControls();
  startVfxLoop();
  syncFromBackend();
  connectWebSocket();
});
