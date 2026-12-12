# AuraDesk AI — Architecture Overview

**Project:** AuraDesk AI (Custom AI Desktop Companion)  
**Author:** Mejbha

## System Design

AuraDesk AI is a modular Windows 10/11 desktop AI companion optimized for low-resource PCs (8–16 GB RAM, CPU-only or AMD Radeon GPUs, no NVIDIA CUDA required). It cleanly separates rendering from intelligence and storage:

- **Python Backend (`backend/`)**: FastAPI + WebSocket server strictly bound to `127.0.0.1` (`localhost`). Handles AI routing, secrets, identity loading, SQLite memory, voice I/O, TTS audio + lip-sync envelopes, and character manifests.
- **Desktop App UI (`desktop_ui/`)**: Standalone dark futuristic 10-section management and chat app launched via `run.bat` (`Launch Companion.bat`).
- **Wallpaper Engine Frontend (`wallpaper/`)**: Lightweight Web Wallpaper (`wallpaper/project.json` + `index.html`) rendered on the Windows desktop with canvas VFX and 20 FPS word-synced lip animation over WebSocket (`ws://127.0.0.1:8765/ws`). Contains zero API keys or AI logic.
- **Character Assets (`assets/characters/`)**: Character-agnostic asset packs (`default/`, `miku_idol/`, or user-imported folders) with per-character `character.json` configs.
- **Configuration (`config/`)**: User-editable `settings.json`, hot-reloadable `identity.txt`, and backend-only `.secrets.json` (git-ignored).

## Module Breakdown

- `backend/main.py`: FastAPI app factory, strict localhost CORS/binding, lifespan startup/shutdown, Ollama warm-up, and hotkey lifecycle.
- `backend/launcher.py`: Finds Edge/Chrome and launches the desktop UI cleanly in standalone app-window mode.
- `backend/state.py`: Companion runtime states (`idle`, `listening`, `thinking`, `speaking`, `error`) and WebSocket broadcast hub.
- `backend/config/`: `paths.py`, `settings.py` (Pydantic validation), `identity.py` (`identity.txt` hot-reloader), `secrets.py` (backend-only key storage), `logging_config.py`.
- `backend/api/`: REST + WebSocket routers:
  - `routes_health.py`, `routes_config.py`, `routes_ws.py`
  - `routes_ai.py`, `routes_memory.py`, `routes_conversations.py`
  - `routes_voice.py`, `routes_character.py`
- `backend/database/`: Thread-safe SQLite connection manager and schema migrations (`data/companion.db`).
- `backend/memory/`: Automatic fact extractor, sensitive-content blocker, manual commands (`Remember this`, `Forget this`, `What do you remember`), relevance retrieval, and conversation history.
- `backend/ai/`: `OllamaClient` (local), `OpenRouterClient` (cloud), `HybridAIRouter` (`auto` / `local` / `cloud`), and `ChatService` (persona, relationship/humor modes, language rules, grounding).
- `backend/voice/`: Global Push-to-Talk (`F8`) and Stop (`F9`) hotkey listener (`pynput`), `sounddevice` I/O, CPU `faster-whisper` STT with quiet-mic normalization + Bangla/Banglish guard, and multi-engine TTS (`kokoro` offline neural, `edge-tts` online neural, `pyttsx3` fallback) + 20 FPS `speech_sync` envelope generator.
- `backend/character/`: Multi-format character importer & `build_render_manifest()` (`PNG`/`JPG`/`WebP`/`GIF`/Sprite Sheet/Live2D + lip-sync frames).
- `backend/startup.py` & `backend/diagnostics.py`: Optional Windows login startup shortcut and non-destructive system diagnostics.
