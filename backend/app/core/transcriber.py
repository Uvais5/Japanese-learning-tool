from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.config import (
    MODELS_DIR,
    WHISPER_MODEL_SIZE,
    get_groq_api_key,
    is_groq_active,
    resolve_device_and_compute,
)
from app.core.groq_client import groq_transcribe_japanese, groq_translate_sentences
from app.core.nlp_processor import tokenize_sentence

_model: Any = None

_SENTENCE_END_CHARS = set("。！？!?…")
_CLAUSE_BREAK_CHARS = set("、,")


def get_whisper_model(force_cpu: bool = False) -> Any:
    """Load and cache the local faster-whisper model lazily with safe CPU fallback."""
    global _model
    from faster_whisper import WhisperModel

    if force_cpu:
        _model = WhisperModel(
            WHISPER_MODEL_SIZE,
            device="cpu",
            compute_type="int8",
            download_root=str(MODELS_DIR),
        )
        return _model

    if _model is None:
        device, compute_type = resolve_device_and_compute()
        try:
            _model = WhisperModel(
                WHISPER_MODEL_SIZE,
                device=device,
                compute_type=compute_type,
                download_root=str(MODELS_DIR),
            )
        except Exception:
            if device != "cpu":
                _model = WhisperModel(
                    WHISPER_MODEL_SIZE,
                    device="cpu",
                    compute_type="int8",
                    download_root=str(MODELS_DIR),
                )
            else:
                raise
    return _model


def _split_words_into_phrases(word_items: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group Whisper word-level items into natural, concise immersion phrase cards."""
    if not word_items:
        return []

    phrases: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    char_count = 0

    for idx, item in enumerate(word_items):
        word_text = item["word"]
        stripped = word_text.strip()
        if not stripped:
            continue

        if current:
            prev = current[-1]
            gap = item["start"] - prev["end"]
            prev_text = prev["word"].strip()
            ends_sentence = bool(prev_text and prev_text[-1] in _SENTENCE_END_CHARS)
            ends_clause = bool(prev_text and prev_text[-1] in _CLAUSE_BREAK_CHARS)

            should_split = (
                ends_sentence
                or gap >= 0.45
                or (ends_clause and char_count >= 10)
                or (char_count >= 16 and gap >= 0.18)
                or char_count >= 24
            )
            if should_split:
                phrases.append(current)
                current = []
                char_count = 0

        current.append(item)
        char_count += len(re.sub(r"\s+", "", stripped))

    if current:
        phrases.append(current)
    return phrases


def _align_english_translations(
    phrases_meta: list[dict[str, Any]],
    en_segments: list[dict[str, Any]],
) -> list[str]:
    """Assign each Japanese phrase its best-matching English translation by time overlap."""
    if not en_segments:
        return [""] * len(phrases_meta)

    results: list[str] = []
    for phrase in phrases_meta:
        p_start = phrase["start"]
        p_end = phrase["end"]
        p_mid = (p_start + p_end) / 2.0

        overlapping: list[tuple[float, str]] = []
        for seg in en_segments:
            overlap = min(p_end, seg["end"]) - max(p_start, seg["start"])
            if overlap > 0:
                overlapping.append((overlap, seg["text"].strip()))

        if overlapping:
            # If one English segment spans multiple short Japanese phrases, keep it clean
            overlapping.sort(key=lambda x: x[0], reverse=True)
            best_text = overlapping[0][1]
            # Combine only if multiple distinct short segments significantly overlap
            if len(overlapping) > 1 and overlapping[1][0] > 0.35 * max(p_end - p_start, 0.2):
                ordered = [
                    seg["text"].strip()
                    for seg in en_segments
                    if (min(p_end, seg["end"]) - max(p_start, seg["start"])) > 0.25 * max(p_end - p_start, 0.2)
                ]
                deduped = list(dict.fromkeys(ordered))
                best_text = " ".join(deduped)
            results.append(best_text)
        else:
            # Nearest neighbor within 1.0s tolerance
            nearest = min(
                en_segments,
                key=lambda seg: abs(((seg["start"] + seg["end"]) / 2.0) - p_mid),
            )
            dist = abs(((nearest["start"] + nearest["end"]) / 2.0) - p_mid)
            results.append(nearest["text"].strip() if dist <= 1.0 else "")

    return results


def _run_whisper_transcribe(audio_path: Path, **kwargs: Any) -> tuple[list[Any], Any]:
    """Execute model.transcribe and fall back to CPU int8 if CUDA DLLs fail at runtime."""
    model = get_whisper_model()
    try:
        segments_gen, info = model.transcribe(str(audio_path), **kwargs)
        return list(segments_gen), info
    except RuntimeError as exc:
        if "cublas" in str(exc).lower() or "cudnn" in str(exc).lower() or "cuda" in str(exc).lower():
            model = get_whisper_model(force_cpu=True)
            segments_gen, info = model.transcribe(str(audio_path), **kwargs)
            return list(segments_gen), info
        raise


def _build_phrases_meta(word_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped_phrases = _split_words_into_phrases(word_items)
    phrases_meta: list[dict[str, Any]] = []
    for group in grouped_phrases:
        sentence_chars: list[str] = []
        char_timings: list[tuple[float, float]] = []
        for item in group:
            clean_word = item["word"].strip()
            if not clean_word:
                continue
            w_start = item["start"]
            w_end = max(item["end"], w_start + 0.05)
            n = len(clean_word)
            step = (w_end - w_start) / max(n, 1)
            for idx, ch in enumerate(clean_word):
                sentence_chars.append(ch)
                char_timings.append((w_start + idx * step, w_start + (idx + 1) * step))

        sentence_text = "".join(sentence_chars).strip()
        if not sentence_text:
            continue

        phrases_meta.append(
            {
                "text": sentence_text,
                "start": round(group[0]["start"], 3),
                "end": round(max(group[-1]["end"], group[0]["start"] + 0.15), 3),
                "char_timings": char_timings,
            }
        )
    return phrases_meta


def transcribe_and_build_sentences(
    audio_path: Path,
    en_subtitles: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run Groq Whisper API (when configured) or local faster-whisper + NLP/JMdict pipeline."""
    word_items: list[dict[str, Any]] = []
    duration = 0.0
    used_groq = False

    if is_groq_active():
        api_key = get_groq_api_key()
        word_items, duration = groq_transcribe_japanese(audio_path, api_key)
        used_groq = True
    else:
        segments_list, info = _run_whisper_transcribe(
            audio_path,
            language="ja",
            task="transcribe",
            word_timestamps=True,
            beam_size=1,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 350},
        )
        duration = float(getattr(info, "duration", 0.0) or 0.0)
        for seg in segments_list:
            if seg.words:
                for w in seg.words:
                    word_items.append(
                        {
                            "word": w.word,
                            "start": float(w.start),
                            "end": float(w.end),
                        }
                    )
            elif seg.text.strip():
                word_items.append(
                    {
                        "word": seg.text,
                        "start": float(seg.start),
                        "end": float(seg.end),
                    }
                )

    phrases_meta = _build_phrases_meta(word_items)

    # Translate phrases: YouTube EN captions -> Groq fast batch LLM -> local Whisper translate
    en_segments = en_subtitles or []
    if en_segments:
        translations = _align_english_translations(phrases_meta, en_segments)
    elif used_groq and phrases_meta:
        translations = groq_translate_sentences(
            [m["text"] for m in phrases_meta],
            get_groq_api_key(),
        )
    elif word_items:
        trans_list, _ = _run_whisper_transcribe(
            audio_path,
            language="ja",
            task="translate",
            beam_size=1,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 350},
        )
        local_en = [
            {
                "start": float(s.start),
                "end": float(s.end),
                "text": s.text.strip(),
            }
            for s in trans_list
            if s.text.strip()
        ]
        translations = _align_english_translations(phrases_meta, local_en)
    else:
        translations = []

    sentences: list[dict[str, Any]] = []
    for idx, meta in enumerate(phrases_meta):
        tokens = tokenize_sentence(
            sentence_text=meta["text"],
            char_timings=meta["char_timings"],
            fallback_start=meta["start"],
            fallback_end=meta["end"],
        )
        if not tokens:
            continue
        sentences.append(
            {
                "id": len(sentences),
                "start": meta["start"],
                "end": meta["end"],
                "text": meta["text"],
                "translation_en": translations[idx] if idx < len(translations) else "",
                "tokens": tokens,
            }
        )

    return {
        "duration": duration,
        "sentences": sentences,
    }
