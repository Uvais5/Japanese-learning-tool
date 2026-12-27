from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Query

from app.config import JMDICT_DB
from app.core.dictionary import is_db_available, lookup_word
from app.core.nlp_processor import analyze_word

router = APIRouter()


@router.get("/status")
def dict_status() -> dict[str, Any]:
    """Return offline JMdict SQLite database availability and entry count."""
    if not is_db_available():
        return {"available": False, "entries": 0}
    conn = sqlite3.connect(JMDICT_DB)
    try:
        count = conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
    finally:
        conn.close()
    return {"available": True, "entries": count}


@router.get("/lookup")
def dict_lookup(
    word: str = Query(..., min_length=1),
    reading: str = Query("", description="Optional hiragana reading"),
    lemma: str = Query("", description="Optional dictionary lemma"),
) -> dict[str, Any]:
    """Look up a Japanese word in the offline JMdict SQLite DB with NLP analysis."""
    analysis = analyze_word(word)
    result = lookup_word(
        surface=word,
        reading=reading or analysis["hiragana"],
        lemma=lemma or analysis["lemma"],
    )
    return {
        **result,
        "analysis": analysis,
    }
