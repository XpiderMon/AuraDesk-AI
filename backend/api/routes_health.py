"""Health, status, and diagnostic log endpoints."""

from __future__ import annotations

import asyncio
import logging
import os
import platform
import signal
import sys
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from backend.api.deps import AppContainer, get_container
from backend.diagnostics import run_diagnostics_report
from backend.startup import StartupManager, launch_uninstaller

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["health"])


class StartupToggleRequest(BaseModel):
    enabled: bool


class UninstallRequest(BaseModel):
    confirm: bool = False
    remove_user_data: bool = False
    launch_uninstaller: bool = True


@router.get("/health")
async def health_check(container: AppContainer = Depends(get_container)) -> dict:
    settings = container.settings_manager.get()
    snap = container.runtime_state.snapshot()
    return {
        "status": "ok",
        "app": settings.app.name,
        "version": settings.app.version,
        "companion_state": snap["companion_state"],
        "uptime_seconds": snap["uptime_seconds"],
        "ws_clients": snap["ws_clients"],
    }


@router.get("/status")
async def system_status(container: AppContainer = Depends(get_container)) -> dict:
    settings = container.settings_manager.get()
    identity = container.identity_manager.get()
    snap = container.runtime_state.snapshot()
    secrets_status = container.secrets_manager.get_status()

    return {
        "status": "ok",
        "app": settings.app.model_dump(),
        "server": settings.server.model_dump(),
        "runtime": snap,
        "identity": {
            "character_name": identity.character_name,
            "loaded_at": identity.loaded_at,
        },
        "ai": {
            "mode": settings.ai.mode,
            "ollama_model": settings.ai.ollama.model,
            "openrouter_model": settings.ai.openrouter.model,
            "secrets": secrets_status,
        },
        "character": settings.character.model_dump(),
        "environment": {
            "python_version": sys.version.split()[0],
            "platform": platform.platform(),
        },
    }


@router.get("/logs")
async def recent_logs(
    limit: int = Query(default=100, ge=1, le=400),
    container: AppContainer = Depends(get_container),
) -> dict:
    entries = container.log_buffer.get_entries(limit=limit)
    return {"count": len(entries), "entries": entries}


@router.get("/diagnostics/report")
async def diagnostics_report(container: AppContainer = Depends(get_container)) -> dict:
    return await run_diagnostics_report(base_dir=container.paths.base_dir)


@router.get("/system/startup")
async def get_startup_status(container: AppContainer = Depends(get_container)) -> dict:
    mgr = StartupManager(container.paths.base_dir)
    return mgr.status()


@router.post("/system/startup")
async def set_startup_status(
    body: StartupToggleRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    mgr = StartupManager(container.paths.base_dir)
    mgr.set_enabled(body.enabled)
    return mgr.status()


@router.post("/system/shutdown")
async def shutdown_server() -> dict:
    """Gracefully shut down the local companion backend."""
    logger.info("Shutdown requested via local API")

    async def _delayed_exit() -> None:
        await asyncio.sleep(0.25)
        try:
            os.kill(os.getpid(), signal.SIGINT)
        except Exception:
            os._exit(0)

    asyncio.create_task(_delayed_exit())
    return {"shutting_down": True}


@router.post("/system/uninstall")
async def uninstall_app(
    body: UninstallRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    """Disable Windows Startup and optionally launch the standalone uninstaller."""
    if not body.confirm:
        raise HTTPException(
            status_code=400,
            detail="Uninstall requires explicit confirmation (confirm=true).",
        )

    mgr = StartupManager(container.paths.base_dir)
    mgr.set_enabled(False)

    launched = False
    if body.launch_uninstaller:
        launched = launch_uninstaller(
            container.paths.base_dir,
            remove_user_data=body.remove_user_data,
        )

        async def _delayed_exit() -> None:
            await asyncio.sleep(0.3)
            try:
                os.kill(os.getpid(), signal.SIGINT)
            except Exception:
                os._exit(0)

        asyncio.create_task(_delayed_exit())

    logger.info(
        "Uninstall initiated (remove_user_data=%s, launched=%s)",
        body.remove_user_data,
        launched,
    )
    return {
        "uninstalling": True,
        "startup_removed": True,
        "remove_user_data": body.remove_user_data,
        "uninstaller_launched": launched,
    }
