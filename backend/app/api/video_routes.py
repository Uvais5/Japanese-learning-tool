from __future__ import annotations

import hashlib
import mimetypes
import re
import shutil
import threading
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from app.config import DOWNLOADS_DIR, WORKSPACE_DIR, is_groq_active
from app.core.downloader import (
    download_youtube_audio,
    download_youtube_video_mp4,
    extract_wav_16k,
    extract_youtube_id,
    parse_subtitle_file,
)
from app.core.transcriber import transcribe_and_build_sentences
from app.db.cache import (
    delete_cached_video,
    delete_other_cached_videos,
    get_cached_video,
    get_video_record,
    list_cached_videos,
    save_cached_video,
)

router = APIRouter()

_ALLOWED_MEDIA_EXTS = {".mp4", ".webm", ".mkv", ".mov", ".m4v", ".mp3", ".wav", ".m4a", ".ogg"}
_LOCKS_GUARD = threading.Lock()
_VIDEO_LOCKS: dict[str, threading.Lock] = {}
_JOBS: dict[str, dict[str, Any]] = {}


def _get_video_lock(video_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        if video_id not in _VIDEO_LOCKS:
            _VIDEO_LOCKS[video_id] = threading.Lock()
        return _VIDEO_LOCKS[video_id]


class ProcessYouTubeRequest(BaseModel):
    url: str
    force: bool = False


class ProcessSampleRequest(BaseModel):
    filename: str = "Video-97801.mp4"
    force: bool = False


def _file_sha1_short(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:12]


def _cleanup_youtube_audio_artifacts(video_id: str) -> None:
    """Remove downloaded YouTube audio/subtitle/info temp files after transcription."""
    yt_dir = DOWNLOADS_DIR / f"yt_{video_id}"
    if not yt_dir.exists():
        return
    for item in yt_dir.iterdir():
        if item.is_file() and item.name != "video.mp4":
            item.unlink(missing_ok=True)
    if not any(yt_dir.iterdir()):
        yt_dir.rmdir()


def _cleanup_video_files(video_id: str) -> None:
    """Remove all stored download/media artifacts for a specific video_id."""
    for folder in (DOWNLOADS_DIR / f"yt_{video_id}", DOWNLOADS_DIR / video_id):
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)


def _cleanup_other_videos(keep_video_id: str) -> None:
    """Remove cached details and disk files for all videos other than keep_video_id."""
    delete_other_cached_videos(keep_video_id)
    keep_names = {keep_video_id, f"yt_{keep_video_id}"}
    if not DOWNLOADS_DIR.exists():
        return
    for entry in DOWNLOADS_DIR.iterdir():
        if entry.name in keep_names:
            continue
        if entry.is_dir():
            shutil.rmtree(entry, ignore_errors=True)
        elif entry.is_file():
            entry.unlink(missing_ok=True)


@router.get("/")
def list_videos() -> dict[str, Any]:
    """List cached videos and indicate whether the workspace sample video is available."""
    sample_path = WORKSPACE_DIR / "Video-97801.mp4"
    return {
        "videos": list_cached_videos(),
        "sample_available": sample_path.exists(),
        "sample_filename": sample_path.name if sample_path.exists() else None,
    }


def _run_youtube_pipeline(url: str, video_id: str, force: bool = False, job_id: Optional[str] = None) -> dict[str, Any]:
    lock = _get_video_lock(video_id)
    with lock:
        if not force:
            cached = get_cached_video(video_id)
            if cached:
                _cleanup_youtube_audio_artifacts(video_id)
                _cleanup_other_videos(video_id)
                return cached

        if job_id and job_id in _JOBS:
            _JOBS[job_id]["stage"] = "Downloading YouTube audio..."

        try:
            dl = download_youtube_audio(url, convert_to_wav=not is_groq_active())
            if job_id and job_id in _JOBS:
                _JOBS[job_id]["stage"] = (
                    "Transcribing & translating via Groq Whisper..."
                    if is_groq_active()
                    else "Transcribing locally with faster-whisper..."
                )
            result = transcribe_and_build_sentences(
                audio_path=dl["audio_path"],
                en_subtitles=dl.get("en_subtitles"),
            )
        finally:
            _cleanup_youtube_audio_artifacts(video_id)

        duration = dl["duration"] or result["duration"]
        payload: dict[str, Any] = {
            "video_id": video_id,
            "source_type": "youtube",
            "source_ref": f"https://www.youtube.com/watch?v={video_id}",
            "media_url": None,
            "title": dl["title"],
            "duration": round(float(duration), 3),
            "sentences": result["sentences"],
        }
        save_cached_video(
            video_id=video_id,
            source_type="youtube",
            source_ref=payload["source_ref"],
            title=payload["title"],
            duration=payload["duration"],
            payload=payload,
        )
        _cleanup_other_videos(video_id)
        return payload


@router.post("/process")
def process_youtube_video(req: ProcessYouTubeRequest) -> dict[str, Any]:
    """Download YouTube audio, transcribe, analyze NLP & glosses, and cache."""
    try:
        video_id = extract_youtube_id(req.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        return _run_youtube_pipeline(req.url, video_id, force=req.force)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Video processing failed: {exc}") from exc


@router.post("/process-async")
def process_youtube_video_async(req: ProcessYouTubeRequest) -> dict[str, Any]:
    """Start YouTube processing in background so Cloudflare/proxies never time out."""
    try:
        video_id = extract_youtube_id(req.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not req.force:
        cached = get_cached_video(video_id)
        if cached:
            _cleanup_youtube_audio_artifacts(video_id)
            _cleanup_other_videos(video_id)
            return {"job_id": video_id, "status": "done", "stage": "Loaded from cache", "result": cached}

    existing = _JOBS.get(video_id)
    if existing and existing.get("status") == "running":
        return {"job_id": video_id, "status": "running", "stage": existing.get("stage", "Processing...")}

    _JOBS[video_id] = {"status": "running", "stage": "Starting YouTube download...", "result": None, "error": None}

    def _worker() -> None:
        try:
            payload = _run_youtube_pipeline(req.url, video_id, force=req.force, job_id=video_id)
            _JOBS[video_id] = {"status": "done", "stage": "Ready", "result": payload, "error": None}
        except Exception as exc:
            _JOBS[video_id] = {"status": "error", "stage": "Failed", "result": None, "error": str(exc)}

    threading.Thread(target=_worker, daemon=True).start()
    return {"job_id": video_id, "status": "running", "stage": _JOBS[video_id]["stage"]}


@router.get("/job/{job_id}")
def get_processing_job(job_id: str) -> dict[str, Any]:
    """Poll background YouTube processing status."""
    job = _JOBS.get(job_id)
    if not job:
        cached = get_cached_video(job_id)
        if cached:
            return {"job_id": job_id, "status": "done", "stage": "Ready", "result": cached}
        raise HTTPException(status_code=404, detail="Job not found")
    return {
        "job_id": job_id,
        "status": job["status"],
        "stage": job.get("stage", ""),
        "result": job.get("result") if job["status"] == "done" else None,
        "error": job.get("error") if job["status"] == "error" else None,
    }


@router.post("/upload")
async def upload_local_video(
    file: UploadFile = File(...),
    subtitle_file: Optional[UploadFile] = File(None),
    force: bool = Form(False),
) -> dict[str, Any]:
    """Upload a local video/audio file (and optional EN .vtt/.srt) and process locally."""
    orig_name = Path(file.filename or "upload.mp4").name
    suffix = Path(orig_name).suffix.lower()
    if suffix not in _ALLOWED_MEDIA_EXTS:
        raise HTTPException(status_code=400, detail=f"Unsupported media extension: {suffix}")

    tmp_path = DOWNLOADS_DIR / f"_tmp_{orig_name}"
    with tmp_path.open("wb") as out:
        shutil.copyfileobj(file.file, out)

    file_hash = _file_sha1_short(tmp_path)
    video_id = f"local_{file_hash}"
    media_dir = DOWNLOADS_DIR / video_id
    media_dir.mkdir(parents=True, exist_ok=True)
    saved_media = media_dir / f"media{suffix}"
    shutil.move(str(tmp_path), str(saved_media))

    en_cues: list[dict[str, Any]] = []
    if subtitle_file and subtitle_file.filename:
        sub_path = media_dir / f"sub{Path(subtitle_file.filename).suffix.lower() or '.vtt'}"
        with sub_path.open("wb") as sf:
            shutil.copyfileobj(subtitle_file.file, sf)
        en_cues = parse_subtitle_file(sub_path)

    if not force and not en_cues:
        cached = get_cached_video(video_id)
        if cached:
            _cleanup_other_videos(video_id)
            return cached

    wav_path = media_dir / "audio_16k.wav"
    try:
        if is_groq_active():
            result = transcribe_and_build_sentences(audio_path=saved_media, en_subtitles=en_cues or None)
        else:
            extract_wav_16k(saved_media, wav_path)
            result = transcribe_and_build_sentences(audio_path=wav_path, en_subtitles=en_cues or None)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Local media processing failed: {exc}") from exc
    finally:
        wav_path.unlink(missing_ok=True)
        for sub_file in media_dir.glob("sub.*"):
            sub_file.unlink(missing_ok=True)

    payload: dict[str, Any] = {
        "video_id": video_id,
        "source_type": "local",
        "source_ref": str(saved_media),
        "media_url": f"/api/video/media/{video_id}",
        "title": Path(orig_name).stem,
        "duration": round(float(result["duration"]), 3),
        "sentences": result["sentences"],
    }
    save_cached_video(
        video_id=video_id,
        source_type="local",
        source_ref=str(saved_media),
        title=payload["title"],
        duration=payload["duration"],
        payload=payload,
    )
    _cleanup_other_videos(video_id)
    return payload


@router.post("/process-sample")
def process_workspace_sample(req: ProcessSampleRequest) -> dict[str, Any]:
    """Process a local sample video file located in the workspace root (e.g. Video-97801.mp4)."""
    safe_name = Path(req.filename).name
    target = (WORKSPACE_DIR / safe_name).resolve()
    if not target.exists() or target.parent != WORKSPACE_DIR.resolve():
        raise HTTPException(status_code=404, detail=f"Sample file not found: {safe_name}")

    video_id = f"local_{_file_sha1_short(target)}"
    if not req.force:
        cached = get_cached_video(video_id)
        if cached:
            _cleanup_other_videos(video_id)
            return cached

    media_dir = DOWNLOADS_DIR / video_id
    media_dir.mkdir(parents=True, exist_ok=True)
    wav_path = media_dir / "audio_16k.wav"
    try:
        extract_wav_16k(target, wav_path)
        result = transcribe_and_build_sentences(audio_path=wav_path)
    finally:
        wav_path.unlink(missing_ok=True)
        if media_dir.exists() and not any(media_dir.iterdir()):
            media_dir.rmdir()

    payload: dict[str, Any] = {
        "video_id": video_id,
        "source_type": "local",
        "source_ref": str(target),
        "media_url": f"/api/video/media/{video_id}",
        "title": target.stem,
        "duration": round(float(result["duration"]), 3),
        "sentences": result["sentences"],
    }
    save_cached_video(
        video_id=video_id,
        source_type="local",
        source_ref=str(target),
        title=payload["title"],
        duration=payload["duration"],
        payload=payload,
    )
    _cleanup_other_videos(video_id)
    return payload


@router.post("/youtube-video/{video_id}")
def prepare_youtube_fallback_stream(video_id: str) -> dict[str, Any]:
    """Download/cache an MP4 stream for a YouTube video when IFrame embedding is blocked."""
    try:
        clean_id = extract_youtube_id(video_id)
        download_youtube_video_mp4(clean_id)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Fallback stream failed: {exc}") from exc
    return {
        "video_id": clean_id,
        "media_url": f"/api/video/media/{clean_id}",
    }


@router.get("/media/{video_id}")
def stream_local_media(video_id: str, request: Request):
    """Stream local video/audio or cached YouTube fallback MP4 with HTTP Range support."""
    record = get_video_record(video_id)
    media_path: Optional[Path] = None
    if record and record["source_type"] == "local":
        media_path = Path(record["source_ref"])
    else:
        yt_fallback = DOWNLOADS_DIR / f"yt_{video_id}" / "video.mp4"
        if yt_fallback.exists():
            media_path = yt_fallback

    if not media_path or not media_path.exists():
        raise HTTPException(status_code=404, detail="Media file not found on disk")

    file_size = media_path.stat().st_size
    content_type, _ = mimetypes.guess_type(str(media_path))
    content_type = content_type or "video/mp4"

    range_header = request.headers.get("range")
    if not range_header:
        return FileResponse(media_path, media_type=content_type)

    match = re.match(r"bytes=(\d+)-(\d*)", range_header)
    if not match:
        return FileResponse(media_path, media_type=content_type)

    start = int(match.group(1))
    end = int(match.group(2)) if match.group(2) else min(start + 1024 * 1024 - 1, file_size - 1)
    end = min(end, file_size - 1)
    if start >= file_size or start > end:
        return JSONResponse(status_code=416, content={"detail": "Range Not Satisfiable"})

    chunk_size = end - start + 1

    def iterfile():
        with media_path.open("rb") as f:
            f.seek(start)
            remaining = chunk_size
            while remaining > 0:
                data = f.read(min(65536, remaining))
                if not data:
                    break
                remaining -= len(data)
                yield data

    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(chunk_size),
    }
    return StreamingResponse(iterfile(), status_code=206, media_type=content_type, headers=headers)


@router.get("/{video_id}")
def get_video(video_id: str) -> dict[str, Any]:
    """Fetch a processed video payload from local SQLite cache."""
    cached = get_cached_video(video_id)
    if not cached:
        raise HTTPException(status_code=404, detail=f"Video '{video_id}' not found in cache")
    return cached


@router.delete("/{video_id}")
def remove_video(video_id: str) -> dict[str, Any]:
    """Remove a processed video from cache and delete its downloaded files."""
    deleted = delete_cached_video(video_id)
    _cleanup_video_files(video_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Video '{video_id}' not found")
    return {"deleted": True, "video_id": video_id}
