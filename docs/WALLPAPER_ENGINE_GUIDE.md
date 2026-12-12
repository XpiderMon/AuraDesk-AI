# Wallpaper Engine Setup & Import Guide

The `wallpaper/` folder is a lightweight Web Wallpaper designed specifically for **Wallpaper Engine on Windows 10**.

It handles **rendering and UI only**—all AI models, API keys, memory, voice recognition, and keyboard shortcuts stay safely inside the local Python backend (`http://127.0.0.1:8765`).

---

## Step-by-Step Import into Wallpaper Engine

1. **Start the Companion Backend**
   - Double-click `Launch Companion.bat` (or run `.venv\Scripts\python.exe -m backend.launcher --no-window`).
   - Verify the Desktop App opens or `http://127.0.0.1:8765/api/health` is reachable.

2. **Open Wallpaper Engine**
   - Open Wallpaper Engine from Steam or your system tray.

3. **Import the Web Wallpaper**
   - Click **Open Wallpaper** (bottom-left) -> **Open from File**.
   - Browse to and select:
     `f:\JAVA PROJECT BACKUP\wallpaperXai\wallpaper\index.html`
   - *(Do not select `project.json` in "Open from File"—Wallpaper Engine treats `.json` files in that dialog as 3D/Scene model files.)*

4. **Enable Interaction (Optional)**
   - In Wallpaper Engine settings, if you want to type into the floating chat overlay or click the `Mic` button on your desktop, keep desktop mouse interaction enabled for Web Wallpapers (Wallpaper Engine handles click-through automatically when desktop icons are focused).
   - Even with mouse interaction off, global Push-to-Talk (`F8`) and Stop (`F9`) work system-wide!

5. **Customize Wallpaper Properties**
   Inside Wallpaper Engine's right-hand properties panel for this wallpaper, you can adjust:
   - **Backend URL**: `http://127.0.0.1:8765` (localhost only)
   - **Desktop Backdrop Style**: `Deep Aurora`, `Minimal Dark Obsidian`, or `Transparent Glass Overlay`
   - **Show Status Badge**: toggle the `READY / LISTENING / THINKING / SPEAKING` indicator
   - **Show Floating Chat Overlay**: toggle the compact desktop chat window

6. **Low-Resource Tips (8 GB RAM / AMD RX-Series)**
   - Keep Wallpaper Engine's **FPS** setting at `24` or `30` FPS.
   - Set **Other application fullscreen** to **Pause** so animations stop automatically while gaming or watching fullscreen video.
   - If the Python backend restarts, the wallpaper reconnects automatically over WebSocket within 1–5 seconds.

---

## Live Browser Preview (Without Wallpaper Engine)

You can preview the exact wallpaper live anytime by opening:

`http://127.0.0.1:8765/wallpaper/`
