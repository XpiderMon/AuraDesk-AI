"""FastAPI application factory and local server entrypoint."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.ai import ChatService, HybridAIRouter
from backend.api.deps import AppContainer
from backend.api.routes_ai import router as ai_router
from backend.api.routes_character import router as character_router
from backend.api.routes_config import router as config_router
from backend.api.routes_conversations import router as conversations_router
from backend.api.routes_health import router as health_router
from backend.api.routes_memory import router as memory_router
from backend.api.routes_voice import router as voice_router
from backend.api.routes_ws import router as ws_router
from backend.character import CharacterManager
from backend.config import (
    AppPaths,
    IdentityManager,
    SecretsManager,
    SettingsManager,
    configure_logging,
)
from backend.database import Database
from backend.memory import ConversationService, MemoryService
from backend.state import RuntimeState
from backend.voice import VoiceService


def create_app(
    base_dir: Path | None = None,
    enable_hotkeys: bool = True,
    warm_up_ai: bool = True,
) -> FastAPI:
    """Create and configure the FastAPI companion backend."""
    paths = AppPaths.from_base(base_dir)
    paths.ensure_directories()

    settings_manager = SettingsManager(paths.settings_file)
    initial_settings = settings_manager.get()
    log_buffer = configure_logging(paths.logs_dir, level=initial_settings.server.log_level)
    identity_manager = IdentityManager(paths.identity_file)
    secrets_manager = SecretsManager(paths.secrets_file)
    runtime_state = RuntimeState()

    db_cfg_path = Path(initial_settings.memory.db_path)
    db_path = db_cfg_path if db_cfg_path.is_absolute() else (paths.base_dir / db_cfg_path)
    database = Database(db_path)
    memory_service = MemoryService(database)
    conversation_service = ConversationService(database)
    hybrid_ai_router = HybridAIRouter()
    chat_service = ChatService(
        settings_manager=settings_manager,
        identity_manager=identity_manager,
        secrets_manager=secrets_manager,
        memory_service=memory_service,
        conversation_service=conversation_service,
        ai_router=hybrid_ai_router,
        runtime_state=runtime_state,
    )
    voice_service = VoiceService(
        settings_manager=settings_manager,
        chat_service=chat_service,
        runtime_state=runtime_state,
    )
    bundled_kokoro = Path(__file__).resolve().parents[1] / "data" / "tts_models"
    if (paths.data_dir / "tts_models" / "kokoro").exists():
        voice_service.tts._kokoro_dir = paths.data_dir / "tts_models" / "kokoro"
    elif (bundled_kokoro / "kokoro").exists():
        voice_service.tts._kokoro_dir = bundled_kokoro / "kokoro"
    character_manager = CharacterManager(paths.characters_dir)

    container = AppContainer(
        paths=paths,
        settings_manager=settings_manager,
        identity_manager=identity_manager,
        secrets_manager=secrets_manager,
        runtime_state=runtime_state,
        log_buffer=log_buffer,
        database=database,
        memory_service=memory_service,
        conversation_service=conversation_service,
        ai_router=hybrid_ai_router,
        chat_service=chat_service,
        voice_service=voice_service,
        character_manager=character_manager,
    )

    logger = logging.getLogger(__name__)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logger.info(
            "Starting %s v%s on http://%s:%d",
            initial_settings.app.name,
            initial_settings.app.version,
            initial_settings.server.host,
            initial_settings.server.port,
        )
        if enable_hotkeys:
            voice_service.hotkeys.start(asyncio.get_running_loop())
        if warm_up_ai and initial_settings.ai.mode in ("auto", "local"):
            asyncio.create_task(
                hybrid_ai_router.ollama.warm_up(
                    base_url=initial_settings.ai.ollama.base_url,
                    model=initial_settings.ai.ollama.model,
                    keep_alive=initial_settings.ai.ollama.keep_alive,
                    num_ctx=initial_settings.ai.ollama.num_ctx,
                )
            )
        yield
        voice_service.hotkeys.stop()
        voice_service.tts.stop()
        voice_service.stt.unload()
        database.close()
        logger.info("Shutting down %s", initial_settings.app.name)

    app = FastAPI(
        title=initial_settings.app.name,
        version=initial_settings.app.version,
        lifespan=lifespan,
    )
    app.state.container = container

    # Allow only localhost origins and local Wallpaper Engine file/null origins.
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^(https?://(127\.0\.0\.1|localhost)(:\d+)?|https?://(appassets\.example|.*lively.*)|null|file://.*)$",
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    app.include_router(health_router)
    app.include_router(config_router)
    app.include_router(memory_router)
    app.include_router(conversations_router)
    app.include_router(ai_router)
    app.include_router(voice_router)
    app.include_router(character_router)
    app.include_router(ws_router)

    if paths.characters_dir.exists():
        app.mount(
            "/assets/characters",
            StaticFiles(directory=str(paths.characters_dir)),
            name="character_assets",
        )

    ui_dir = paths.desktop_ui_dir
    if not (ui_dir / "index.html").exists():
        bundled_ui = Path(__file__).resolve().parents[1] / "desktop_ui"
        if (bundled_ui / "index.html").exists():
            ui_dir = bundled_ui

    if ui_dir.exists():
        app.mount("/static", StaticFiles(directory=str(ui_dir)), name="desktop_ui_static")

    wp_dir = paths.wallpaper_dir
    if not (wp_dir / "index.html").exists():
        bundled_wp = Path(__file__).resolve().parents[1] / "wallpaper"
        if (bundled_wp / "index.html").exists():
            wp_dir = bundled_wp

    if wp_dir.exists():
        app.mount("/wallpaper", StaticFiles(directory=str(wp_dir), html=True), name="wallpaper_frontend")

    @app.get("/", include_in_schema=False)
    async def serve_desktop_ui():
        index_file = ui_dir / "index.html"
        if index_file.exists():
            return FileResponse(index_file)
        return JSONResponse({"status": "ok", "message": "Desktop UI assets not found."})

    return app


def run_server() -> None:
    """Run the backend strictly bound to localhost."""
    paths = AppPaths.from_base()
    paths.ensure_directories()
    settings = SettingsManager(paths.settings_file).get()
    app = create_app(paths.base_dir)
    uvicorn.run(
        app,
        host=settings.server.host,
        port=settings.server.port,
        log_level=settings.server.log_level.lower(),
    )


if __name__ == "__main__":
    run_server()
