# AuraDesk AI — Custom AI Desktop Companion

[![Author](https://img.shields.io/badge/Made%20by-Mejbha-22d3ee?style=for-the-badge)](https://github.com/XpiderMon/AuraDesk-AI)
[![Platform](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D6?style=for-the-badge&logo=windows)](https://www.microsoft.com)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI%20%2B%20SQLite-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)

> **AuraDesk AI** is a modular, low-resource **Windows AI Desktop Companion** that brings an interactive animated character to your desktop via **Wallpaper Engine**, complete with **word-synced lip animation**, **humanlike neural voices**, **push-to-talk speech recognition** (English, Bangla & Banglish), **Hybrid AI** (Local Ollama + Cloud OpenRouter), **SQLite persistent long-term memory**, and a **character-agnostic customization UI**.

Engineered to run smoothly on everyday Windows PCs (**8–16 GB RAM, CPU-only or AMD Radeon RX-series GPUs** — no NVIDIA CUDA GPU required).

---

## Highlights & Key Features

- **Animated Desktop Companion (Wallpaper Engine Web Wallpaper)**
  - Lightweight HTML/CSS/JS renderer (`wallpaper/`) connected to the local Python backend via WebSocket (`ws://127.0.0.1:8765/ws`) with auto-reconnect.
  - **20 FPS Word-Synced Lip Movement**: Computes a real-time speech amplitude envelope (`speech_sync`) during voice playback and drives `speaking_closed`, `speaking_mid`, and `speaking` character sprites, reactive VFX halo rings, particles, and live captions.
  - **Configurable Floating Chat Overlay**: Toggle chat ON/OFF, choose from 5 screen positions (`bottom-left`, `bottom-right`, `top-left`, `top-right`, `bottom-center`), adjust opacity, and toggle VFX directly from the desktop app.
- **Character-Agnostic Customization System**
  - Includes a ready-to-use `miku_idol` multi-pose character pack (`idle`, `listening`, `thinking`, `speaking`, `speaking_closed`, `speaking_mid`) and a minimal `default` pack.
  - Import your own **PNG (transparent)**, **JPG**, **WebP**, **Animated GIF**, **Sprite Sheets**, or **Live2D** packs via **02 Character Manager** without touching Python code.
  - Adjust character scale, X/Y offset, background transparency, idle/listening/thinking/speaking animations, and preview live before applying.
- **Humanlike Voice Assistant (STT + Neural TTS)**
  - **Push-to-Talk (`F8`)** & **Stop Speaking (`F9`)** global Windows shortcuts (or on-screen buttons).
  - **CPU Speech Recognition (`faster-whisper`)**: Defaults to `base` (`int8`) with quiet-mic peak normalization, `< 0.22s` accidental-tap filtering, and language protection for **English (`en`)**, **Bangla (`bn`)**, **Banglish (`banglish`)**, and **`auto`**.
  - **Humanlike Neural Voices**: Supports offline neural **Kokoro ONNX** (`af_heart`, `af_bella`, `af_sarah`, etc.), online **Edge Neural TTS** (`en-US-AvaMultilingualNeural`, `en-US-EmmaMultilingualNeural`, `bn-BD-NabanitaNeural`), and Windows **SAPI5 (`pyttsx3`)** fallback — with automatic markdown/symbol cleanup before speaking.
- **Hybrid AI Brain & Live Internet Search**
  - **Free Live Internet Search (`web_search.py`)**: Automatically searches live weather (Open-Meteo), web answers (DuckDuckGo), encyclopedic facts (Wikipedia API), and current headlines (Google News RSS) for factual/current questions — $0, no search API key required, and toggleable in **03 AI Provider**.
  - **Local AI (Ollama)**: Private offline inference (e.g., `llama3.2:1b`, `qwen2.5:3b`) with startup model pre-warming and auto-detection.
  - **Cloud AI (OpenRouter)**: Optional cloud models with backend-only API key storage, model presets, and rate-limit/auth error reporting.
  - **Automatic Hybrid Mode**: Prefers local Ollama, falls back to OpenRouter only when configured, and always displays which provider answered.
  - **GUI Persona Controls**: Switch between **Friend**, **Girlfriend**, **Boyfriend**, or **Custom** mode, **Humor Style** (`funny`, `playful`, `chill`, `sweet`), **Language** (`auto`, `en`, `bn`, `banglish`), and a PG-13 **Clean Language Filter**.
- **Persistent SQLite Long-Term Memory & History**
  - Survives restarts and AI provider/model switches (`data/companion.db`).
  - Automatically extracts durable facts/preferences/projects while blocking passwords, API keys, and sensitive tokens.
  - Supports manual memory commands (`"Remember this: ..."`, `"Forget this: ..."`, `"What do you remember about me?"`), relevance retrieval (injects matching context instead of the whole database), JSON export, inline edit/delete, and searchable conversation threads.
- **Hot-Reloadable Identity**
  - Edit `config/identity.txt` in **07 Personality Editor** (form or raw text) and reload immediately without restarting the server.

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Backend** | Python 3.11+, FastAPI, Uvicorn, Pydantic v2, WebSockets, SQLite |
| **Desktop App UI** | Vanilla HTML5, CSS3, JavaScript (launched in standalone Edge/Chrome app window) |
| **Desktop Wallpaper** | Wallpaper Engine Web Wallpaper + HTML5 Canvas VFX (`wallpaper/`) |
| **Local & Cloud AI** | Ollama REST API, OpenRouter Chat Completions API (`httpx`) |
| **Speech-to-Text** | `faster-whisper` (CTranslate2 `int8` CPU), `sounddevice`, `soundfile`, `numpy` |
| **Text-to-Speech** | `kokoro-onnx` (offline neural), `edge-tts` (online neural), `pyttsx3` (SAPI5 fallback) |
| **Hotkeys & Imaging** | `pynput`, `Pillow` |
| **Testing** | `pytest`, `pytest-asyncio` (46 automated tests) |

---

## Quick Start (Windows 10 / 11)

### 1. First-Time Setup
Double-click **`setup.bat`** (or run it in PowerShell/CMD):
```bat
setup.bat
```
This checks Python 3.11+, creates `.venv`, installs dependencies from `requirements.txt`, initializes `config/` and `data/companion.db`, and runs diagnostics.

### 2. Optional Local AI (Ollama)
1. Install [Ollama for Windows](https://ollama.com).
2. Pull a lightweight model for CPU / 8–16 GB RAM:
   ```powershell
   ollama pull llama3.2:1b
   ```
   *(For stronger offline Bangla/Banglish replies, `ollama pull qwen2.5:3b` is recommended.)*

### 3. Launch AuraDesk AI
Double-click **`run.bat`** (or **`Launch Companion.bat`**):
```bat
run.bat
```
The local backend starts on `http://127.0.0.1:8765` and opens the standalone Desktop App window.

### 4. Connect Wallpaper Engine
See **[docs/WALLPAPER_ENGINE_GUIDE.md](docs/WALLPAPER_ENGINE_GUIDE.md)** for complete details. Quick steps:
1. Keep AuraDesk AI running (`run.bat`).
2. Open **Wallpaper Engine** → **Open Wallpaper** → **Open Offline Wallpaper**.
3. Select `wallpaper\index.html` *(do **not** import PNG/JSON assets into Wallpaper Engine's 3D Scene Editor)*.
4. Anytime preview in browser: `http://127.0.0.1:8765/wallpaper/`.

### 5. Stop, Diagnostics & Updates
- **`stop.bat`** (or **Quit Backend** in the sidebar): Cleanly stops the local server.
- **`diagnostics.bat`**: Verifies Python, SQLite, Ollama, OpenRouter status, microphones, speakers, active character, and Wallpaper files.
- **`update.bat`**: Updates packages and runs `pytest` while keeping your `config/`, `data/`, and `assets/characters/`.
- **`uninstall.bat`**: Stops the backend, removes the Windows Startup shortcut and `.venv`/logs/caches, and asks whether to keep or delete `data/` and `config/.secrets.json` (also available in **09 Startup & App**).

---

## Desktop App Sections (10-Tab Control Center)

1. **01 Dashboard**: Quick Chat, Hold-to-Talk / Stop Voice buttons, quick **Relationship / Humor / Language** switchers, live state triggers (`idle`, `listening`, `thinking`, `speaking`), and system summary.
2. **02 Character Manager**: Browse/import PNG, GIF, WebP, sprite sheets, or Live2D files, customize size/position/transparency, preview animations, and switch active characters live.
3. **03 AI Provider**: Switch `auto` / `local` (Ollama) / `cloud` (OpenRouter), inspect Ollama models, and store your OpenRouter key securely in `config/.secrets.json`.
4. **04 Voice Settings**: Select microphone/speaker, hotkeys (`F8` / `F9`), language (`auto` / `en` / `bn` / `banglish`), Faster-Whisper model (`tiny` / `base` / `small`), TTS engine (`kokoro` / `edge-tts` / `pyttsx3`), adult female voice presets, speed, and volume.
5. **05 Memory Manager**: Search, filter, add, edit, delete, export JSON, test retrieval, or run manual memory commands.
6. **06 Conversations**: Search, rename, continue, or delete persistent SQLite chat threads.
7. **07 Personality Editor**: Configure relationship vibe, humor style, clean-language filter, and `config/identity.txt` with instant hot-reload + live prompt preview.
8. **08 Wallpaper Engine**: Toggle chat overlay, change chat position (5 placements), adjust chat opacity, toggle VFX/status badge, and set FPS cap.
9. **09 Startup & App**: Configure server port/log level, optional Windows login startup shortcut, and **Uninstall AuraDesk AI**.
10. **10 Diagnostics & Logs**: Run system readiness checks, monitor WebSocket status, and filter live backend logs.

---

## Project Structure

```text
AuraDesk-AI/
├── backend/
│   ├── main.py              # FastAPI app factory & localhost server
│   ├── launcher.py          # Standalone Edge/Chrome app window launcher
│   ├── diagnostics.py       # System & hardware readiness checks
│   ├── startup.py           # Optional Windows Startup folder integration
│   ├── state.py             # Companion state & WebSocket broadcast hub
│   ├── ai/                  # Ollama, OpenRouter, HybridAIRouter, ChatService, Live Web Search
│   ├── api/                 # REST & WebSocket routers
│   ├── character/           # CharacterManager & multi-format manifest builder
│   ├── config/              # Settings, hot-reloadable identity, backend-only secrets, logs
│   ├── database/            # SQLite schema & thread-safe connection wrapper
│   ├── memory/              # Auto-extractor, safety guard, manual commands, retrieval
│   └── voice/               # Push-to-Talk hotkeys, sounddevice I/O, Faster-Whisper STT, TTS + lip-sync
├── desktop_ui/              # Dark futuristic 10-section Desktop App UI
├── wallpaper/               # Lightweight Wallpaper Engine Web Wallpaper + Canvas VFX
├── assets/characters/       # User-customizable character packs (default/, miku_idol/)
├── config/                  # settings.json, identity.txt (.secrets.json is git-ignored)
├── data/                    # companion.db & downloaded Kokoro models (git-ignored)
├── docs/                    # Architecture & Wallpaper Engine guides
├── tests/                   # 46 automated pytest tests
├── setup.bat / run.bat / stop.bat / update.bat / diagnostics.bat / uninstall.bat
└── Launch Companion.bat / Stop Companion.bat
```

---

## Security & Privacy

- Backend binds strictly to `127.0.0.1` / `localhost` / `::1` (`0.0.0.0` is rejected).
- API keys live only in `config/.secrets.json` (or `OPENROUTER_API_KEY` env var), git-ignored, and never exposed to frontend JavaScript or Wallpaper Engine.
- Sensitive credential patterns (API keys, passwords, tokens) are blocked from SQLite memory storage.
- No arbitrary AI-generated shell/command execution exists anywhere in the backend.

---

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

---

## Uploading to GitHub (First-Time Push)

The `.gitignore` is already configured to exclude `.venv/`, `config/.secrets.json`, `.env`, `data/`, and `logs/` so no private keys or local database files are uploaded.

```bash
git init
git add .
git commit -m "Initial release: AuraDesk AI Desktop Companion by Mejbha"
git branch -M main
git remote add origin https://github.com/XpiderMon/AuraDesk-AI.git
git push -u origin main
```

---

## Author

**Made by Mejbha**  
If you use or customize this project, please keep the credit or star the repository.
