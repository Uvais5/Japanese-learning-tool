from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.core.shadowing import check_shadowing_audio

router = APIRouter()


@router.post("/check")
async def shadow_check(
    audio: UploadFile = File(...),
    expected_text: str = Form(...),
    expected_hiragana: str = Form(""),
) -> dict[str, Any]:
    """Transcribe user's mic recording locally and score against expected Japanese phrase."""
    audio_bytes = await audio.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Uploaded audio recording is empty.")

    try:
        return check_shadowing_audio(
            audio_bytes=audio_bytes,
            filename=audio.filename or "recording.webm",
            expected_text=expected_text,
            expected_hiragana=expected_hiragana,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Shadowing evaluation failed: {exc}") from exc
