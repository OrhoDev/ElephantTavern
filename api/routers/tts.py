"""Voice endpoints. Keys stay on this server. The response is audio bytes."""

from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from api.localhost_guard import require_localhost

router = APIRouter(tags=["tts"])


class TtsSettingsBody(BaseModel):
    provider: Optional[str] = None
    spans: Optional[str] = None
    auto_read: Optional[bool] = None
    narrator_voice: Optional[str] = None
    character_voice: Optional[str] = None
    character_voices: Optional[Dict[str, str]] = None
    elevenlabs_key: Optional[str] = None


class TtsSegment(BaseModel):
    text: str
    voice: Optional[str] = None


class TtsSpeakBody(BaseModel):
    text: str = ""
    voice: Optional[str] = None
    verbatim: bool = False
    segments: Optional[List[TtsSegment]] = None


@router.get("/tts/settings")
def tts_settings():
    from engine.tts import public_settings

    return public_settings()


@router.post("/tts/settings")
def tts_settings_save(body: TtsSettingsBody, request: Request):
    require_localhost(request)
    from engine.keys import set_key
    from engine.tts import public_settings, save_settings

    if body.elevenlabs_key is not None and str(body.elevenlabs_key).strip():
        set_key("ELEVENLABS_API_KEY", str(body.elevenlabs_key).strip())
    save_settings(body.model_dump(exclude={"elevenlabs_key"}))
    return public_settings()


@router.get("/tts/voices")
def tts_voices(provider: str = ""):
    from engine.tts import list_voices

    return {"voices": list_voices(provider)}


@router.post("/tts/speak")
def tts_speak(body: TtsSpeakBody):
    from engine.tts import synthesize, synthesize_sequence

    if body.segments:
        parts = []
        total = 0
        for seg in body.segments[:40]:
            bit = str(seg.text or "").strip()
            if not bit:
                continue
            room = 8000 - total
            if room <= 0:
                break
            if len(bit) > room:
                bit = bit[:room]
            parts.append((bit, str(seg.voice or "")))
            total += len(bit)
        if not parts:
            raise HTTPException(status_code=400, detail="Nothing to speak.")
        try:
            audio, media = synthesize_sequence(parts)
        except RuntimeError as ex:
            raise HTTPException(status_code=400, detail=str(ex)) from ex
        return Response(content=audio, media_type=media)

    text = str(body.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Nothing to speak.")
    if len(text) > 8000:
        text = text[:8000]
    try:
        audio, media = synthesize(
            text,
            voice=str(body.voice or ""),
            verbatim=bool(body.verbatim),
        )
    except RuntimeError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    return Response(content=audio, media_type=media)
