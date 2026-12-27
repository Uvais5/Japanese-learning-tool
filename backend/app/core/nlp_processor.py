from __future__ import annotations

import re
import unicodedata
from typing import Any

import jaconv

from app.core.dictionary import lookup_word

_tagger: Any = None
_cutlet: Any = None
_janome: Any = None
_backend_mode: str | None = None  # "fugashi" | "janome"

_KANJI_RE = re.compile(r"[\u4e00-\u9faf\u3400-\u4dbf々]")
_PUNCT_RE = re.compile(r"^[\s\u3000-\u303f\uff01-\uff0f\uff1a-\uff20\uff3b-\uff40\uff5b-\uff65!\"#$%&'()*+,\-./:;<=>?@\[\\\]^_`{|}~…・]+$")

# Grammatical POS tags where inline glosses add clutter rather than meaning
_SKIP_GLOSS_POS1 = {"助詞", "記号", "補助記号"}
_ALLOW_AUX_GLOSS = {"ない": "not", "ず": "without", "ぬ": "not", "たい": "want"}
_COMMON_OVERRIDES = {
    "大丈夫": "okay",
    "じゃ": "",
    "ない": "not",
    "無い": "not",
    "どう": "how",
    "頭": "head",
    "痛い": "painful",
    "お腹": "stomach",
    "リンゴ": "apple",
    "りんご": "apple",
    "いちご": "strawberry",
    "苺": "strawberry",
    "水": "water",
    "お水": "water",
    "いいえ": "no",
    "じゃあ": "well then",
    "何": "what",
    "君": "you",
    "好き": "like",
    "私": "I",
    "わたし": "I",
    "僕": "I",
    "ぼく": "I",
    "いただき": "receive",
    "助け": "help",
    "毎日": "every day",
    "日本語": "Japanese",
}


def _ensure_nlp_backend() -> str:
    global _tagger, _cutlet, _janome, _backend_mode
    if _backend_mode is not None:
        return _backend_mode
    try:
        import cutlet
        import fugashi

        _tagger = fugashi.Tagger()
        _cutlet = cutlet.Cutlet()
        _cutlet.use_foreign_spelling = False
        _backend_mode = "fugashi"
        return _backend_mode
    except ImportError:
        from janome.tokenizer import Tokenizer

        _janome = Tokenizer()
        _backend_mode = "janome"
        return _backend_mode


def _iter_tokens(text: str) -> list[dict[str, str]]:
    mode = _ensure_nlp_backend()
    if mode == "fugashi":
        return [_extract_fugashi_features(w) for w in _tagger(text)]
    return [_extract_janome_features(w) for w in _janome.tokenize(text)]


def _to_romaji(hiragana: str, surface: str) -> str:
    mode = _ensure_nlp_backend()
    if mode == "fugashi" and _cutlet is not None:
        return _cutlet.romaji(hiragana or surface).strip().lower()
    raw = jaconv.kata2hira(hiragana or surface)
    return jaconv.kana2alphabet(raw).strip().lower()


def contains_kanji(text: str) -> bool:
    return bool(_KANJI_RE.search(text))


def is_punctuation(text: str) -> bool:
    return bool(_PUNCT_RE.match(text))


def normalize_japanese(text: str) -> str:
    """Normalize Japanese text to clean hiragana without punctuation for comparison."""
    text = unicodedata.normalize("NFKC", text or "").strip()
    parts: list[str] = []
    for tok in _iter_tokens(text):
        if is_punctuation(tok["surface"]):
            continue
        parts.append(tok["hiragana"])
    return "".join(parts)


def _extract_fugashi_features(word: Any) -> dict[str, str]:
    surface = word.surface
    feat = word.feature
    pos1 = getattr(feat, "pos1", "") or ""
    pos2 = getattr(feat, "pos2", "") or ""
    kana = getattr(feat, "kana", None) or getattr(feat, "pron", None) or surface
    hiragana = jaconv.kata2hira(kana)
    # UniDic lemma can look like "食べる-taberu" or "食べ物"; keep base Japanese portion
    raw_lemma = getattr(feat, "lemma", None) or surface
    lemma = raw_lemma.split("-")[0] if "-" in raw_lemma else raw_lemma
    orth_base = getattr(feat, "orthBase", None) or lemma
    return {
        "surface": surface,
        "hiragana": hiragana,
        "lemma": orth_base or lemma,
        "pos1": pos1,
        "pos2": pos2,
    }


def _extract_janome_features(word: Any) -> dict[str, str]:
    surface = word.surface
    pos_parts = (word.part_of_speech or "").split(",")
    pos1 = pos_parts[0] if len(pos_parts) > 0 else ""
    pos2 = pos_parts[1] if len(pos_parts) > 1 else ""
    reading = word.reading if word.reading and word.reading != "*" else surface
    hiragana = jaconv.kata2hira(reading)
    lemma = word.base_form if word.base_form and word.base_form != "*" else surface
    return {
        "surface": surface,
        "hiragana": hiragana,
        "lemma": lemma,
        "pos1": pos1,
        "pos2": pos2,
    }


def analyze_word(surface: str) -> dict[str, str]:
    """Return hiragana reading, romaji, and dictionary lemma for a token."""
    hiragana_parts: list[str] = []
    lemmas: list[str] = []

    for info in _iter_tokens(surface):
        hiragana_parts.append(info["hiragana"])
        lemmas.append(info["lemma"])

    hiragana = "".join(hiragana_parts)
    romaji = _to_romaji(hiragana, surface)
    return {
        "surface": surface,
        "hiragana": hiragana,
        "romaji": romaji,
        "lemma": "".join(lemmas) or surface,
    }


def _resolve_inline_gloss(surface: str, hiragana: str, lemma: str, pos1: str) -> str:
    if surface in _COMMON_OVERRIDES:
        return _COMMON_OVERRIDES[surface]

    if pos1 in _SKIP_GLOSS_POS1:
        return ""

    if pos1 == "助動詞":
        return _ALLOW_AUX_GLOSS.get(lemma, _ALLOW_AUX_GLOSS.get(surface, ""))

    # Skip tiny conjugated copula/light-verb stems when unhelpful
    if surface in {"し", "て", "で", "た", "だ", "です", "ます", "じゃ", "うん", "えっ", "てる"}:
        return ""

    entry = lookup_word(surface=surface, reading=hiragana, lemma=lemma)
    if entry.get("found"):
        return entry.get("short_gloss", "")
    return ""


def tokenize_sentence(
    sentence_text: str,
    char_timings: list[tuple[float, float]] | None = None,
    fallback_start: float = 0.0,
    fallback_end: float = 0.0,
) -> list[dict[str, Any]]:
    """Tokenize a full Japanese sentence, merge prefixes, map timings, and attach glosses."""
    raw_words = _iter_tokens(sentence_text)

    # Merge honorific prefixes (お/ご) with following noun, e.g., お + 腹 -> お腹
    merged_tokens: list[dict[str, str]] = []
    i = 0
    while i < len(raw_words):
        info = raw_words[i]
        if (
            info["pos1"] in {"接頭辞", "接頭詞"}
            and info["surface"] in {"お", "ご", "御"}
            and i + 1 < len(raw_words)
        ):
            nxt = raw_words[i + 1]
            if not is_punctuation(nxt["surface"]):
                merged_tokens.append(
                    {
                        "surface": info["surface"] + nxt["surface"],
                        "hiragana": info["hiragana"] + nxt["hiragana"],
                        "lemma": info["surface"] + nxt["lemma"],
                        "pos1": nxt["pos1"],
                        "pos2": nxt["pos2"],
                    }
                )
                i += 2
                continue
        merged_tokens.append(info)
        i += 1

    tokens: list[dict[str, Any]] = []
    cursor = 0
    text_len = len(sentence_text)

    for tok in merged_tokens:
        surface = tok["surface"]
        idx = sentence_text.find(surface, cursor)
        if idx == -1:
            idx = cursor
        span_start = idx
        span_end = min(text_len, idx + len(surface))
        cursor = span_end

        if is_punctuation(surface):
            continue

        if char_timings and span_start < len(char_timings) and span_end > span_start:
            slice_timings = char_timings[span_start:span_end]
            t_start = min(t[0] for t in slice_timings)
            t_end = max(t[1] for t in slice_timings)
        else:
            ratio_s = span_start / max(text_len, 1)
            ratio_e = span_end / max(text_len, 1)
            span_dur = max(fallback_end - fallback_start, 0.1)
            t_start = fallback_start + ratio_s * span_dur
            t_end = fallback_start + ratio_e * span_dur

        hiragana = tok["hiragana"]
        romaji = _to_romaji(hiragana, surface)
        # Clean particle reading edge-cases for display romaji
        if surface == "は" and tok["pos1"] == "助詞":
            hiragana = "は"
            romaji = "ha"
        elif surface == "へ" and tok["pos1"] == "助詞":
            hiragana = "へ"
            romaji = "he"
        elif surface == "を" and tok["pos1"] == "助詞":
            hiragana = "を"
            romaji = "o"

        gloss = _resolve_inline_gloss(
            surface=surface,
            hiragana=hiragana,
            lemma=tok["lemma"],
            pos1=tok["pos1"],
        )

        tokens.append(
            {
                "surface": surface,
                "hiragana": hiragana,
                "has_kanji": contains_kanji(surface),
                "romaji": romaji,
                "lemma": tok["lemma"],
                "pos": tok["pos1"],
                "gloss": gloss,
                "start": round(float(t_start), 3),
                "end": round(float(t_end), 3),
            }
        )

    return tokens
