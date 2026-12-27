from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from pydantic import BaseModel

from app.config import (
    GROQ_ASR_MODEL,
    get_asr_engine,
    get_groq_api_key,
    is_groq_active,
    save_runtime_settings,
)

router = APIRouter()


class UpdateSettingsRequest(BaseModel):
    groq_api_key: Optional[str] = None
    asr_engine: Optional[str] = None


def _mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 10:
        return "*" * len(key)
    return f"{key[:6]}...{key[-4:]}"


@router.get("/")
def get_settings() -> dict[str, Any]:
    key = get_groq_api_key()
    return {
        "groq_configured": bool(key),
        "groq_key_masked": _mask_key(key),
        "groq_active": is_groq_active(),
        "asr_engine": get_asr_engine(),
        "groq_model": GROQ_ASR_MODEL,
    }


@router.post("/")
def update_settings(req: UpdateSettingsRequest) -> dict[str, Any]:
    save_runtime_settings(
        groq_api_key=req.groq_api_key,
        asr_engine=req.asr_engine,
    )
    key = get_groq_api_key()
    return {
        "saved": True,
        "groq_configured": bool(key),
        "groq_key_masked": _mask_key(key),
        "groq_active": is_groq_active(),
        "asr_engine": get_asr_engine(),
        "groq_model": GROQ_ASR_MODEL,
    }
