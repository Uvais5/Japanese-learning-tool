from __future__ import annotations

import json
import mimetypes
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import httpx

from app.config import GROQ_ASR_MODEL, GROQ_LLM_MODEL, get_ffmpeg_path

GROQ_TRANSCRIBE_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
MAX_UPLOAD_BYTES = 23 * 1024 * 1024  # Keep safely under Groq's 25 MB limit
_GROQ_DIRECT_EXTS = {".flac", ".mp3", ".mp4", ".mpeg", ".mpga", ".m4a", ".ogg", ".wav", ".webm"}
_MIME_BY_EXT = {
    ".webm": "audio/webm",
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".mpga": "audio/mpeg",
    ".mpeg": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".mp4": "video/mp4",
    ".flac": "audio/flac",
}
_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def _media_duration_seconds(path: Path) -> float:
    try:
        import av

        with av.open(str(path)) as container:
            if container.duration:
                return float(container.duration) / 1_000_000.0
            for stream in container.streams:
                if stream.duration and stream.time_base:
                    return float(stream.duration * stream.time_base)
    except Exception:
        pass

    # Fallback via ffmpeg stderr when PyAV is not installed (e.g. Termux/slim servers)
    try:
        proc = subprocess.run(
            [get_ffmpeg_path(), "-i", str(path)],
            capture_output=True,
            text=True,
            check=False,
        )
        m = _DURATION_RE.search(proc.stderr or "")
        if m:
            h, mn, sec = int(m.group(1)), int(m.group(2)), float(m.group(3))
            return h * 3600.0 + mn * 60.0 + sec
    except Exception:
        pass
    return 0.0


def _prepare_audio_chunks(audio_path: Path, work_dir: Path) -> list[tuple[Path, float]]:
    """Upload directly if <23MB; split with -c copy for m4a/mp3/ogg when >23MB; else compress."""
    ext = audio_path.suffix.lower()
    if ext in _GROQ_DIRECT_EXTS and audio_path.exists() and audio_path.stat().st_size <= MAX_UPLOAD_BYTES:
        return [(audio_path, 0.0)]

    ffmpeg_bin = get_ffmpeg_path()

    # Fast stream-copy split for long audio files (0s re-encoding)
    if ext in {".m4a", ".mp3", ".ogg"} and audio_path.exists():
        copy_pattern = str(work_dir / f"groq_copy_%03d{ext}")
        copy_proc = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-i",
                str(audio_path),
                "-f",
                "segment",
                "-segment_time",
                "1200",
                "-c",
                "copy",
                copy_pattern,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        copy_chunks = sorted(work_dir.glob(f"groq_copy_*{ext}"))
        if (
            copy_proc.returncode == 0
            and copy_chunks
            and all(c.stat().st_size <= MAX_UPLOAD_BYTES for c in copy_chunks)
        ):
            chunks: list[tuple[Path, float]] = []
            offset = 0.0
            for c in copy_chunks:
                chunks.append((c, offset))
                offset += _media_duration_seconds(c)
            return chunks

    compressed = work_dir / "groq_upload.mp3"
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(audio_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "48k",
        str(compressed),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not compressed.exists():
        raise RuntimeError(f"ffmpeg compression for Groq failed: {proc.stderr[-300:]}")

    if compressed.stat().st_size <= MAX_UPLOAD_BYTES:
        return [(compressed, 0.0)]

    # Split into 20-minute chunks for very long videos (>1 hour)
    chunk_pattern = str(work_dir / "groq_chunk_%03d.mp3")
    split_cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(compressed),
        "-f",
        "segment",
        "-segment_time",
        "1200",
        "-c",
        "copy",
        chunk_pattern,
    ]
    split_proc = subprocess.run(split_cmd, capture_output=True, text=True, check=False)
    if split_proc.returncode != 0:
        raise RuntimeError(f"ffmpeg chunk split failed: {split_proc.stderr[-300:]}")

    chunks: list[tuple[Path, float]] = []
    offset = 0.0
    for chunk_path in sorted(work_dir.glob("groq_chunk_*.mp3")):
        chunks.append((chunk_path, offset))
        offset += _media_duration_seconds(chunk_path)
    return chunks


def groq_transcribe_japanese(audio_path: Path, api_key: str) -> tuple[list[dict[str, Any]], float]:
    """Transcribe Japanese audio via Groq Whisper API with word-level timestamps."""
    headers = {"Authorization": f"Bearer {api_key}"}
    all_words: list[dict[str, Any]] = []
    total_duration = _media_duration_seconds(audio_path)

    with tempfile.TemporaryDirectory(prefix="groq_asr_") as tmpdir:
        chunks = _prepare_audio_chunks(audio_path, Path(tmpdir))
        candidate_asr_models = list(dict.fromkeys([GROQ_ASR_MODEL, "whisper-large-v3-turbo", "whisper-large-v3"]))
        with httpx.Client(timeout=180.0) as client:
            for chunk_path, offset in chunks:
                ext = chunk_path.suffix.lower()
                mime_type = _MIME_BY_EXT.get(ext) or mimetypes.guess_type(chunk_path.name)[0] or "audio/mpeg"
                resp = None
                for asr_model in candidate_asr_models:
                    with chunk_path.open("rb") as audio_file:
                        files = {"file": (chunk_path.name, audio_file, mime_type)}
                        data = {
                            "model": asr_model,
                            "language": "ja",
                            "response_format": "verbose_json",
                            "timestamp_granularities[]": ["word", "segment"],
                        }
                        resp = client.post(GROQ_TRANSCRIBE_URL, headers=headers, files=files, data=data)
                    if resp.status_code == 200:
                        break
                    if resp.status_code in {413, 429} and "rate_limit" in resp.text.lower():
                        continue
                    break

                if resp is None or resp.status_code != 200:
                    detail = resp.text[:400] if resp is not None else "No response"
                    code = resp.status_code if resp is not None else 500
                    raise RuntimeError(f"Groq Whisper API error ({code}): {detail}")

                payload = resp.json()
                chunk_dur = float(payload.get("duration") or 0.0)
                if offset + chunk_dur > total_duration:
                    total_duration = offset + chunk_dur

                words = payload.get("words") or []
                if words:
                    for w in words:
                        text = str(w.get("word") or "").strip()
                        if not text:
                            continue
                        all_words.append(
                            {
                                "word": text,
                                "start": float(w.get("start", 0.0)) + offset,
                                "end": float(w.get("end", 0.0)) + offset,
                            }
                        )
                else:
                    for seg in payload.get("segments") or []:
                        text = str(seg.get("text") or "").strip()
                        if not text:
                            continue
                        all_words.append(
                            {
                                "word": text,
                                "start": float(seg.get("start", 0.0)) + offset,
                                "end": float(seg.get("end", 0.0)) + offset,
                            }
                        )

    return all_words, total_duration


def groq_translate_sentences(sentences_texts: list[str], api_key: str) -> list[str]:
    """Translate Japanese phrase lines to natural English in fast JSON batches via Groq."""
    if not sentences_texts:
        return []

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    translations: list[str] = []
    batch_size = 120
    candidate_models = list(
        dict.fromkeys([GROQ_LLM_MODEL, "qwen/qwen3.8-27b", "openai/gpt-oss-20b", "openai/gpt-oss-120b"])
    )

    with httpx.Client(timeout=60.0) as client:
        for i in range(0, len(sentences_texts), batch_size):
            batch = sentences_texts[i : i + batch_size]
            indexed_input = [{"id": idx, "ja": txt} for idx, txt in enumerate(batch)]
            batch_result: list[str] | None = None

            for model_name in candidate_models:
                body = {
                    "model": model_name,
                    "temperature": 0.1,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "You translate short Japanese subtitle phrases into natural, concise English. "
                                "Return strictly JSON: {\"translations\": [\"...\", ...]} with the EXACT same length "
                                "and order as the input array."
                            ),
                        },
                        {
                            "role": "user",
                            "content": json.dumps({"items": indexed_input}, ensure_ascii=False),
                        },
                    ],
                }
                try:
                    resp = client.post(GROQ_CHAT_URL, headers=headers, json=body)
                    if resp.status_code == 404:
                        continue
                    if resp.status_code != 200:
                        break
                    content = resp.json()["choices"][0]["message"]["content"]
                    parsed = json.loads(content)
                    items = parsed.get("translations") or []
                    batch_result = [
                        str(items[idx]).strip() if idx < len(items) else ""
                        for idx in range(len(batch))
                    ]
                    break
                except Exception:
                    continue

            translations.extend(batch_result if batch_result is not None else [""] * len(batch))

    return translations


def groq_transcribe_short_clip(audio_path: Path, api_key: str) -> str:
    """Transcribe a short shadowing recording via Groq Whisper API."""
    headers = {"Authorization": f"Bearer {api_key}"}
    with httpx.Client(timeout=60.0) as client:
        with audio_path.open("rb") as f:
            files = {"file": (audio_path.name, f, "audio/wav")}
            data = {
                "model": GROQ_ASR_MODEL,
                "language": "ja",
                "response_format": "json",
            }
            resp = client.post(GROQ_TRANSCRIBE_URL, headers=headers, files=files, data=data)
    if resp.status_code != 200:
        raise RuntimeError(f"Groq Whisper API error ({resp.status_code}): {resp.text[:300]}")
    return str(resp.json().get("text") or "").strip()
