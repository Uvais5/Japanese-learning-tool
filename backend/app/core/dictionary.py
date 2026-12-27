from __future__ import annotations

import re
import sqlite3
from functools import lru_cache
from typing import Any

from app.config import JMDICT_DB

_PAREN_RE = re.compile(r"\s*\([^)]*\)")


def clean_short_gloss(raw_gloss: str) -> str:
    """Produce a concise 1-2 word inline gloss suitable for phrase cards."""
    if not raw_gloss:
        return ""
    text = _PAREN_RE.sub("", raw_gloss).strip()
    if ";" in text:
        text = text.split(";", 1)[0].strip()
    if "," in text and len(text) > 18:
        text = text.split(",", 1)[0].strip()
    words = text.split()
    if len(words) > 3:
        text = " ".join(words[:3])
    return text.strip(" ,;:-")


def is_db_available() -> bool:
    return JMDICT_DB.exists() and JMDICT_DB.stat().st_size > 0


@lru_cache(maxsize=4096)
def lookup_word(surface: str, reading: str = "", lemma: str = "") -> dict[str, Any]:
    """Look up a Japanese word in the local JMdict SQLite database."""
    if not is_db_available():
        return {
            "found": False,
            "query": surface,
            "short_gloss": "",
            "senses": [],
        }

    candidates = []
    for term in (lemma, surface, reading):
        if term and term not in candidates:
            candidates.append(term)

    if not candidates:
        return {"found": False, "query": surface, "short_gloss": "", "senses": []}

    conn = sqlite3.connect(JMDICT_DB)
    conn.row_factory = sqlite3.Row
    try:
        rows = []
        # Prefer exact kanji + reading match first
        if lemma and reading:
            rows = conn.execute(
                """
                SELECT kanji, reading, pos, short_gloss, all_glosses, priority
                FROM entries
                WHERE kanji = ? AND (reading = ? OR reading_hira = ?)
                ORDER BY priority DESC, id ASC
                LIMIT 8
                """,
                (lemma, reading, reading),
            ).fetchall()

        if not rows and surface and reading:
            rows = conn.execute(
                """
                SELECT kanji, reading, pos, short_gloss, all_glosses, priority
                FROM entries
                WHERE kanji = ? AND (reading = ? OR reading_hira = ?)
                ORDER BY priority DESC, id ASC
                LIMIT 8
                """,
                (surface, reading, reading),
            ).fetchall()

        if not rows:
            for term in candidates:
                rows = conn.execute(
                    """
                    SELECT kanji, reading, pos, short_gloss, all_glosses, priority
                    FROM entries
                    WHERE kanji = ? OR reading = ? OR reading_hira = ?
                    ORDER BY
                        CASE WHEN kanji = ? THEN 0 ELSE 1 END,
                        CASE WHEN reading = ? OR reading_hira = ? THEN 0 ELSE 1 END,
                        priority DESC,
                        id ASC
                    LIMIT 8
                    """,
                    (term, term, term, term, reading or term, reading or term),
                ).fetchall()
                if rows:
                    break

        if not rows:
            return {"found": False, "query": surface, "short_gloss": "", "senses": []}

        senses = []
        for row in rows:
            gloss_list = [g.strip() for g in row["all_glosses"].split(" | ") if g.strip()]
            senses.append(
                {
                    "kanji": row["kanji"] or "",
                    "reading": row["reading"] or "",
                    "pos": row["pos"] or "",
                    "short_gloss": clean_short_gloss(row["short_gloss"]),
                    "glosses": gloss_list,
                }
            )

        best_short = senses[0]["short_gloss"] if senses else ""
        return {
            "found": True,
            "query": surface,
            "short_gloss": best_short,
            "senses": senses,
        }
    finally:
        conn.close()
