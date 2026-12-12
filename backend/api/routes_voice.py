"""REST API routes for voice devices, Push-to-Talk, transcription, and TTS playback."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from backend.ai.types import AIProviderError
from backend.api.deps import AppContainer, get_container
from backend.voice.types import VoiceError

router = APIRouter(prefix="/api/voice", tags=["voice"])


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=8000)


class PTTStopRequest(BaseModel):
    conversation_id: int | None = None
    speak_reply: bool = True


@router.get("/status")
async def voice_status(container: AppContainer = Depends(get_container)) -> dict:
    return container.voice_service.get_status()


@router.get("/devices")
async def voice_devices(container: AppContainer = Depends(get_container)) -> dict:
    return container.voice_service.list_devices_and_voices()


@router.post("/ptt/start")
async def start_ptt(container: AppContainer = Depends(get_container)) -> dict:
    try:
        return await container.voice_service.start_ptt()
    except VoiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/ptt/stop")
async def stop_ptt(
    body: PTTStopRequest | None = None,
    container: AppContainer = Depends(get_container),
) -> dict:
    req = body or PTTStopRequest()
    try:
        return await container.voice_service.stop_ptt_and_process(
            conversation_id=req.conversation_id,
            speak_reply=req.speak_reply,
        )
    except VoiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except AIProviderError as exc:
        status = 429 if exc.status_code == 429 else (502 if exc.status_code in (401, 403) else 503)
        raise HTTPException(status_code=status, detail=str(exc)) from exc


@router.post("/transcribe")
async def transcribe_audio(
    file: UploadFile = File(...),
    chat: bool = Form(default=False),
    speak_reply: bool = Form(default=False),
    conversation_id: int | None = Form(default=None),
    container: AppContainer = Depends(get_container),
) -> dict:
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded audio file is empty.")
    try:
        return await container.voice_service.transcribe_audio_bytes(
            raw_bytes=raw,
            run_chat=chat,
            conversation_id=conversation_id,
            speak_reply=speak_reply,
        )
    except VoiceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AIProviderError as exc:
        status = 429 if exc.status_code == 429 else (502 if exc.status_code in (401, 403) else 503)
        raise HTTPException(status_code=status, detail=str(exc)) from exc


@router.post("/speak")
async def speak_text(
    body: SpeakRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    try:
        completed = await container.voice_service.speak_text(body.text)
        return {"spoken": completed}
    except VoiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/stop")
async def stop_speaking(container: AppContainer = Depends(get_container)) -> dict:
    return await container.voice_service.stop_speaking()
