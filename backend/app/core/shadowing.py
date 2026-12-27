from __future__ import annotations

import difflib
import tempfile
from pathlib import Path
from typing import Any

from app.config import get_groq_api_key, is_groq_active
from app.core.downloader import extract_wav_16k
from app.core.groq_client import groq_transcribe_short_clip
from app.core.nlp_processor import normalize_japanese, tokenize_sentence
from app.core.transcriber import _run_whisper_transcribe


def check_shadowing_audio(
    audio_bytes: bytes,
    filename: str,
    expected_text: str,
    expected_hiragana: str = "",
) -> dict[str, Any]:
    """Transcribe recorded mic audio via Groq or local Whisper and score against expected phrase."""
    suffix = Path(filename or "recording.webm").suffix or ".webm"

    with tempfile.TemporaryDirectory(prefix="shadow_") as tmpdir:
        tmp_path = Path(tmpdir)
        raw_audio = tmp_path / f"input{suffix}"
        wav_audio = tmp_path / "mic_16k.wav"
        raw_audio.write_bytes(audio_bytes)
        extract_wav_16k(raw_audio, wav_audio)

        if is_groq_active():
            spoken_text = groq_transcribe_short_clip(wav_audio, get_groq_api_key())
        else:
            segments, _ = _run_whisper_transcribe(
                wav_audio,
                language="ja",
                task="transcribe",
                vad_filter=True,
            )
            spoken_text = "".join(seg.text for seg in segments).strip()

    spoken_hiragana = normalize_japanese(spoken_text)
    target_hiragana = (
        normalize_japanese(expected_hiragana)
        if expected_hiragana
        else normalize_japanese(expected_text)
    )

    if not spoken_text:
        similarity = 0.0
    elif target_hiragana:
        similarity = difflib.SequenceMatcher(None, target_hiragana, spoken_hiragana).ratio()
    else:
        similarity = difflib.SequenceMatcher(None, expected_text, spoken_text).ratio()

    score = round(similarity * 100)

    expected_tokens = tokenize_sentence(expected_text)
    token_feedback: list[dict[str, Any]] = []
    for tok in expected_tokens:
        tok_kana = tok["hiragana"] or tok["surface"]
        matched = bool(tok_kana and tok_kana in spoken_hiragana)
        token_feedback.append(
            {
                "surface": tok["surface"],
                "hiragana": tok["hiragana"],
                "romaji": tok["romaji"],
                "matched": matched,
            }
        )

    return {
        "expected_text": expected_text,
        "expected_hiragana": target_hiragana,
        "spoken_text": spoken_text,
        "spoken_hiragana": spoken_hiragana,
        "score": score,
        "passed": score >= 75,
        "token_feedback": token_feedback,
    }
