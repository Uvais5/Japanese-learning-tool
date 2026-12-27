from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

# Ensure base Python DLL directory (e.g. Anaconda Library\bin) is discoverable for SSL/TLS
_base_lib_bin = Path(sys.base_prefix) / "Library" / "bin"
if _base_lib_bin.is_dir():
    _lib_str = str(_base_lib_bin)
    if _lib_str not in os.environ.get("PATH", ""):
        os.environ["PATH"] = _lib_str + os.pathsep + os.environ.get("PATH", "")
    if hasattr(os, "add_dll_directory"):
        try:
            os.add_dll_directory(_lib_str)
        except OSError:
            pass

BASE_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = BASE_DIR / ".env"
load_dotenv(ENV_FILE)

WORKSPACE_DIR = BASE_DIR.parent
APP_DIR = BASE_DIR / "app"
DB_DIR = APP_DIR / "db"
MODELS_DIR = BASE_DIR / "models"
DOWNLOADS_DIR = BASE_DIR / "downloads"
BIN_DIR = BASE_DIR / "bin"
FRONTEND_DIR = WORKSPACE_DIR / "frontend"

APP_CACHE_DB = DB_DIR / "app_cache.db"
JMDICT_DB = DB_DIR / "jmdict.sqlite"

for directory in (DB_DIR, MODELS_DIR, DOWNLOADS_DIR, BIN_DIR):
    directory.mkdir(parents=True, exist_ok=True)

WHISPER_MODEL_SIZE = os.getenv("WHISPER_MODEL", "small")
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "auto")
WHISPER_COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "auto")

GROQ_ASR_MODEL = os.getenv("GROQ_ASR_MODEL", "whisper-large-v3-turbo")
GROQ_LLM_MODEL = os.getenv("GROQ_LLM_MODEL", "qwen/qwen3.8-27b")
_ASR_ENGINE = os.getenv("ASR_ENGINE", "auto").strip().lower()
_GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()


def get_groq_api_key() -> str:
    return _GROQ_API_KEY


def get_asr_engine() -> str:
    return _ASR_ENGINE


def is_groq_active() -> bool:
    return bool(_GROQ_API_KEY) and _ASR_ENGINE in {"auto", "groq"}


def save_runtime_settings(groq_api_key: Optional[str] = None, asr_engine: Optional[str] = None) -> None:
    """Persist Groq API key and ASR engine preference to backend/.env and memory."""
    global _GROQ_API_KEY, _ASR_ENGINE
    if groq_api_key is not None:
        _GROQ_API_KEY = groq_api_key.strip()
        os.environ["GROQ_API_KEY"] = _GROQ_API_KEY
    if asr_engine is not None and asr_engine.strip().lower() in {"auto", "groq", "local"}:
        _ASR_ENGINE = asr_engine.strip().lower()
        os.environ["ASR_ENGINE"] = _ASR_ENGINE

    existing: dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            k, v = stripped.split("=", 1)
            existing[k.strip()] = v.strip()

    existing["GROQ_API_KEY"] = _GROQ_API_KEY
    existing["ASR_ENGINE"] = _ASR_ENGINE
    ENV_FILE.write_text(
        "\n".join(f"{k}={v}" for k, v in existing.items()) + "\n",
        encoding="utf-8",
    )


def _cuda_runtime_available() -> bool:
    """Verify CUDA device count AND that CUDA 12 cuBLAS/cuDNN runtime libraries load."""
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() <= 0:
            return False
        if os.name == "nt":
            import ctypes

            ctypes.WinDLL("cublas64_12.dll")
        return True
    except Exception:
        return False


def resolve_device_and_compute() -> tuple[str, str]:
    """Select CUDA or CPU device and appropriate CTranslate2 compute type."""
    device = WHISPER_DEVICE
    if device == "auto":
        device = "cuda" if _cuda_runtime_available() else "cpu"

    compute = WHISPER_COMPUTE_TYPE
    if compute == "auto":
        compute = "int8_float16" if device == "cuda" else "int8"

    return device, compute


def get_ffmpeg_path() -> str:
    """Return system ffmpeg binary path or fall back to imageio-ffmpeg bundled binary."""
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg

    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def get_ytdlp_path() -> Optional[str]:
    """Return bundled backend/bin/yt-dlp.exe or system yt-dlp binary if available."""
    bundled = BIN_DIR / ("yt-dlp.exe" if os.name == "nt" else "yt-dlp")
    if bundled.exists():
        return str(bundled)
    return shutil.which("yt-dlp")
