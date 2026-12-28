from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import yt_dlp

from app.config import BASE_DIR, DOWNLOADS_DIR, get_ffmpeg_path, get_ytdlp_path

_YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_VTT_TIME_RE = re.compile(
    r"(?:(\d{2}):)?(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*(?:(\d{2}):)?(\d{2}):(\d{2})[.,](\d{3})"
)
_TAG_RE = re.compile(r"<[^>]+>")


def extract_youtube_id(url_or_id: str) -> str:
    """Extract the 11-character YouTube video ID from a URL or raw ID."""
    value = url_or_id.strip()
    if _YT_ID_RE.match(value):
        return value

    parsed = urlparse(value)
    host = parsed.netloc.lower()
    if "youtu.be" in host:
        vid = parsed.path.strip("/").split("/")[0]
        if _YT_ID_RE.match(vid):
            return vid
    if "youtube.com" in host or "youtube-nocookie.com" in host:
        if parsed.path == "/watch":
            vid = parse_qs(parsed.query).get("v", [""])[0]
            if _YT_ID_RE.match(vid):
                return vid
        parts = [p for p in parsed.path.split("/") if p]
        for marker in ("shorts", "embed", "live", "v"):
            if marker in parts:
                idx = parts.index(marker)
                if idx + 1 < len(parts) and _YT_ID_RE.match(parts[idx + 1]):
                    return parts[idx + 1]

    raise ValueError(f"Could not extract a valid YouTube video ID from: {url_or_id}")


def _to_seconds(h: str | None, m: str, s: str, ms: str) -> float:
    return (int(h or 0) * 3600) + (int(m) * 60) + int(s) + (int(ms) / 1000.0)


def parse_subtitle_file(sub_path: Path) -> list[dict[str, Any]]:
    """Parse VTT or SRT subtitle cues into [{start, end, text}]."""
    if not sub_path.exists():
        return []
    raw = sub_path.read_text(encoding="utf-8", errors="ignore")
    cues: list[dict[str, Any]] = []
    lines = raw.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        match = _VTT_TIME_RE.search(line)
        if not match:
            i += 1
            continue
        start = _to_seconds(*match.groups()[:4])
        end = _to_seconds(*match.groups()[4:])
        i += 1
        text_lines: list[str] = []
        while i < len(lines) and lines[i].strip():
            cleaned = _TAG_RE.sub("", lines[i]).strip()
            if cleaned and not cleaned.startswith("WEBVTT"):
                text_lines.append(cleaned)
            i += 1
        text = " ".join(text_lines).strip()
        text = re.sub(r"\s+", " ", text)
        if text:
            # Avoid exact duplicate rolling YouTube auto-caption lines
            if cues and cues[-1]["text"] == text and abs(cues[-1]["end"] - start) < 0.5:
                cues[-1]["end"] = max(cues[-1]["end"], end)
            else:
                cues.append({"start": start, "end": end, "text": text})
    return cues


def extract_wav_16k(input_media: Path, output_wav: Path) -> Path:
    """Extract 16 kHz mono WAV audio from a local audio/video file via ffmpeg."""
    ffmpeg_bin = get_ffmpeg_path()
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(input_media),
        "-vn",
        "-acodec",
        "pcm_s16le",
        "-ar",
        "16000",
        "-ac",
        "1",
        str(output_wav),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not output_wav.exists():
        raise RuntimeError(f"ffmpeg audio extraction failed: {proc.stderr[-400:]}")
    return output_wav


def _download_with_ytdlp_cli(
    ytdlp_bin: str,
    video_id: str,
    yt_url: str,
    work_dir: Path,
    prefer_compact_audio: bool = False,
) -> dict[str, Any]:
    """Download best audio and info.json using yt-dlp CLI with IPv4 and client fallbacks."""
    out_tmpl = str(work_dir / f"{video_id}.%(ext)s")
    base_cmd = [
        ytdlp_bin,
        "--no-playlist",
        "--no-warnings",
        "--no-part",
        "--force-ipv4",
    ]
    if shutil.which("node"):
        base_cmd.extend(["--js-runtimes", "node"])
    cookies_file = BASE_DIR / "cookies.txt"
    if cookies_file.exists():
        base_cmd.extend(["--cookies", str(cookies_file)])

    # In Groq mode, prefer <=96kbps (<23MB for ~35-50m) so it uploads directly without ffmpeg re-encoding
    fmt = (
        "bestaudio[ext=webm][filesize<23M]/bestaudio[ext=m4a][filesize<23M]/"
        "bestaudio[abr<=96]/bestaudio/best"
        if prefer_compact_audio
        else "bestaudio/best"
    )

    # 1. Try default + fallback YouTube player clients to bypass 403 Forbidden
    client_args_list: list[str | None] = [
        None,
        "youtube:player_client=android_vr",
        "youtube:player_client=tv",
        "youtube:player_client=web_safari",
    ]
    last_err = ""
    succeeded = False
    for extra_arg in client_args_list:
        for stale in work_dir.glob(f"{video_id}.*"):
            if stale.suffix.lower() not in {".vtt"}:
                stale.unlink(missing_ok=True)
        audio_cmd = [*base_cmd]
        if extra_arg:
            audio_cmd.extend(["--extractor-args", extra_arg])
        audio_cmd.extend(["-f", fmt, "--write-info-json", "-o", out_tmpl, yt_url])

        proc = subprocess.run(audio_cmd, capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            succeeded = True
            break
        last_err = (proc.stderr or proc.stdout or "").strip()

    if not succeeded:
        raise RuntimeError(last_err[-500:] if last_err else "yt-dlp audio download failed")

    # 2. Best-effort English subtitle download; ignore 429/missing subs (Whisper translates locally)
    sub_cmd = [
        *base_cmd,
        "--skip-download",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs",
        "en,en-orig,en-US",
        "--sub-format",
        "vtt",
        "-o",
        out_tmpl,
        yt_url,
    ]
    try:
        subprocess.run(sub_cmd, capture_output=True, text=True, timeout=15, check=False)
    except Exception:
        pass

    info_path = work_dir / f"{video_id}.info.json"
    info: dict[str, Any] = {}
    if info_path.exists():
        info = json.loads(info_path.read_text(encoding="utf-8", errors="ignore"))
    return info


def download_youtube_audio(url_or_id: str, convert_to_wav: bool = True) -> dict[str, Any]:
    """Download temporary audio and optional English captions from YouTube via yt-dlp."""
    video_id = extract_youtube_id(url_or_id)
    work_dir = DOWNLOADS_DIR / f"yt_{video_id}"
    work_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg_bin = get_ffmpeg_path()

    wav_path = work_dir / f"{video_id}.wav"
    out_tmpl = str(work_dir / f"{video_id}.%(ext)s")
    yt_url = f"https://www.youtube.com/watch?v={video_id}"

    # Remove stale media files before fresh download
    for old_file in work_dir.glob(f"{video_id}.*"):
        if old_file.suffix.lower() not in {".vtt"}:
            try:
                old_file.unlink()
            except OSError:
                pass

    info: dict[str, Any] | None = None
    ytdlp_bin = get_ytdlp_path()
    prefer_compact = not convert_to_wav
    if ytdlp_bin:
        info = _download_with_ytdlp_cli(
            ytdlp_bin,
            video_id,
            yt_url,
            work_dir,
            prefer_compact_audio=prefer_compact,
        )
    else:
        fmt = (
            "bestaudio[ext=webm][filesize<23M]/bestaudio[ext=m4a][filesize<23M]/"
            "bestaudio[abr<=96]/bestaudio/best"
            if prefer_compact
            else "bestaudio/best"
        )
        base_opts: dict[str, Any] = {
            "format": fmt,
            "outtmpl": out_tmpl,
            "nopart": True,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
        }
        if Path(ffmpeg_bin).exists():
            base_opts["ffmpeg_location"] = str(Path(ffmpeg_bin).parent)

        last_err: Exception | None = None
        for clients in (["android_vr"], ["tv_simply"], ["android", "ios"], None):
            opts = dict(base_opts)
            if clients is not None:
                opts["extractor_args"] = {"youtube": {"player_client": clients}}
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(yt_url, download=True)
                break
            except Exception as exc:
                last_err = exc
                continue
        if info is None:
            raise RuntimeError(f"YouTube download failed for {video_id}: {last_err}")

    title = (info or {}).get("title") or f"YouTube Video ({video_id})"
    duration = float((info or {}).get("duration") or 0.0)

    audio_path = wav_path
    if not wav_path.exists():
        audio_files = [
            p
            for p in work_dir.glob(f"{video_id}.*")
            if p.suffix.lower() not in {".vtt", ".srt", ".json", ".part", ".ytdl"}
        ]
        if not audio_files:
            raise RuntimeError("yt-dlp did not produce an audio file.")
        if convert_to_wav:
            extract_wav_16k(audio_files[0], wav_path)
            audio_path = wav_path
        else:
            audio_path = audio_files[0]

    en_cues: list[dict[str, Any]] = []
    for vtt_file in sorted(work_dir.glob(f"{video_id}*.vtt")):
        en_cues = parse_subtitle_file(vtt_file)
        if en_cues:
            break

    return {
        "video_id": video_id,
        "title": title,
        "duration": duration,
        "audio_path": audio_path,
        "en_subtitles": en_cues,
    }


def download_youtube_video_mp4(url_or_id: str) -> Path:
    """Download/mux a playable MP4 for a YouTube video (used when YouTube embed is blocked)."""
    video_id = extract_youtube_id(url_or_id)
    work_dir = DOWNLOADS_DIR / f"yt_{video_id}"
    work_dir.mkdir(parents=True, exist_ok=True)
    target_mp4 = work_dir / "video.mp4"
    if target_mp4.exists() and target_mp4.stat().st_size > 10_000:
        return target_mp4

    yt_url = f"https://www.youtube.com/watch?v={video_id}"
    ytdlp_bin = get_ytdlp_path()
    ffmpeg_bin = get_ffmpeg_path()

    raw_vid = work_dir / "_raw_video.mp4"
    raw_aud = work_dir / "_raw_audio.m4a"
    for p in (raw_vid, raw_aud, target_mp4):
        if p.exists():
            p.unlink()

    if ytdlp_bin:
        js_args = ["--js-runtimes", "node"] if shutil.which("node") else []
        # Try 720p/480p H.264 video + m4a audio separately and mux with imageio-ffmpeg
        cmd_vid = [
            ytdlp_bin,
            "--no-playlist",
            "--no-warnings",
            *js_args,
            "-f",
            "bestvideo[height<=720][ext=mp4][vcodec^=avc1]/bestvideo[height<=720][ext=mp4]/18",
            "-o",
            str(raw_vid),
            yt_url,
        ]
        p_vid = subprocess.run(cmd_vid, capture_output=True, text=True, check=False)

        cmd_aud = [
            ytdlp_bin,
            "--no-playlist",
            "--no-warnings",
            *js_args,
            "-f",
            "bestaudio[ext=m4a]/140/bestaudio",
            "-o",
            str(raw_aud),
            yt_url,
        ]
        p_aud = subprocess.run(cmd_aud, capture_output=True, text=True, check=False)

        if p_vid.returncode == 0 and raw_vid.exists() and p_aud.returncode == 0 and raw_aud.exists():
            mux = subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-i",
                    str(raw_vid),
                    "-i",
                    str(raw_aud),
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-movflags",
                    "+faststart",
                    str(target_mp4),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if mux.returncode == 0 and target_mp4.exists():
                for tmp in (raw_vid, raw_aud):
                    tmp.unlink(missing_ok=True)
                return target_mp4

        # Fallback: single progressive MP4 (format 18)
        cmd_prog = [
            ytdlp_bin,
            "--no-playlist",
            "--no-warnings",
            *js_args,
            "-f",
            "18/best[ext=mp4]/best",
            "-o",
            str(target_mp4),
            yt_url,
        ]
        p_prog = subprocess.run(cmd_prog, capture_output=True, text=True, check=False)
        if p_prog.returncode == 0 and target_mp4.exists():
            return target_mp4
        raise RuntimeError(f"Failed to download fallback video: {(p_prog.stderr or p_vid.stderr)[-300:]}")

    opts = {
        "format": "18/best[ext=mp4]/best",
        "outtmpl": str(target_mp4),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([yt_url])
    if not target_mp4.exists():
        raise RuntimeError("Fallback MP4 download failed.")
    return target_mp4
