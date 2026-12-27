from __future__ import annotations

import gzip
import re
import sqlite3
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

# Allow running directly from backend/ or workspace root
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import JMDICT_DB, MODELS_DIR

JMDICT_URLS = [
    "http://ftp.edrdg.org/pub/Nihongo/JMdict_e.gz",
    "https://ftp.edrdg.org/pub/Nihongo/JMdict_e.gz",
]

_PAREN_RE = re.compile(r"\s*\([^)]*\)")


def _kata_to_hira(text: str) -> str:
    out = []
    for ch in text:
        code = ord(ch)
        if 0x30A1 <= code <= 0x30F6:
            out.append(chr(code - 0x60))
        else:
            out.append(ch)
    return "".join(out)


def _priority_score(pri_tags: list[str]) -> int:
    score = 0
    for tag in pri_tags:
        if tag in {"ichi1", "news1", "spec1", "gai1"}:
            score += 50
        elif tag in {"ichi2", "news2", "spec2", "gai2"}:
            score += 20
        elif tag.startswith("nf") and tag[2:].isdigit():
            rank = int(tag[2:])
            score += max(1, 50 - rank)
    return score


def _short_gloss(glosses: list[str]) -> str:
    for g in glosses:
        cleaned = _PAREN_RE.sub("", g).strip()
        if ";" in cleaned:
            cleaned = cleaned.split(";", 1)[0].strip()
        if "," in cleaned and len(cleaned) > 18:
            cleaned = cleaned.split(",", 1)[0].strip()
        words = cleaned.split()
        if len(words) > 3:
            cleaned = " ".join(words[:3])
        if cleaned:
            return cleaned
    return glosses[0] if glosses else ""


def download_jmdict_gz(dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 1_000_000:
        print(f"Using cached JMdict archive: {dest}")
        return dest

    dest.parent.mkdir(parents=True, exist_ok=True)
    last_err: Exception | None = None
    for url in JMDICT_URLS:
        try:
            print(f"Downloading {url} ...")
            req = urllib.request.Request(url, headers={"User-Agent": "JPImmersionPlayer/1.0"})
            with urllib.request.urlopen(req, timeout=120) as resp, dest.open("wb") as out:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)
            print(f"Downloaded JMdict archive ({dest.stat().st_size // 1024} KB)")
            return dest
        except Exception as exc:
            last_err = exc
            print(f"Failed from {url}: {exc}")
    raise RuntimeError(f"Unable to download JMdict_e.gz: {last_err}")


def build_database(gz_path: Path, db_path: Path) -> int:
    tmp_db = db_path.with_suffix(".sqlite.tmp")
    if tmp_db.exists():
        tmp_db.unlink()

    conn = sqlite3.connect(tmp_db)
    conn.execute("PRAGMA journal_mode = OFF")
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute(
        """
        CREATE TABLE entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ent_seq TEXT NOT NULL,
            kanji TEXT NOT NULL,
            reading TEXT NOT NULL,
            reading_hira TEXT NOT NULL,
            pos TEXT NOT NULL,
            short_gloss TEXT NOT NULL,
            all_glosses TEXT NOT NULL,
            priority INTEGER NOT NULL DEFAULT 0
        )
        """
    )

    batch: list[tuple[str, str, str, str, str, str, str, int]] = []
    total_rows = 0

    with gzip.open(gz_path, "rb") as gz_file:
        context = ET.iterparse(gz_file, events=("end",))
        for _, elem in context:
            if elem.tag != "entry":
                continue

            ent_seq = elem.findtext("ent_seq", default="").strip()

            kanjis: list[str] = []
            k_pris: list[str] = []
            for k_ele in elem.findall("k_ele"):
                keb = k_ele.findtext("keb", default="").strip()
                if keb:
                    kanjis.append(keb)
                for pri in k_ele.findall("ke_pri"):
                    if pri.text:
                        k_pris.append(pri.text.strip())

            readings: list[str] = []
            r_pris: list[str] = []
            for r_ele in elem.findall("r_ele"):
                reb = r_ele.findtext("reb", default="").strip()
                if reb:
                    readings.append(reb)
                for pri in r_ele.findall("re_pri"):
                    if pri.text:
                        r_pris.append(pri.text.strip())

            pos_list: list[str] = []
            gloss_list: list[str] = []
            for sense in elem.findall("sense"):
                for pos in sense.findall("pos"):
                    if pos.text and pos.text.strip() not in pos_list:
                        pos_list.append(pos.text.strip())
                for gl in sense.findall("gloss"):
                    lang = gl.attrib.get("{http://www.w3.org/XML/1998/namespace}lang", "eng")
                    if lang == "eng" and gl.text and gl.text.strip():
                        gloss_list.append(gl.text.strip())

            if gloss_list and readings:
                short = _short_gloss(gloss_list)
                all_g = " | ".join(gloss_list[:12])
                pos_str = ", ".join(pos_list[:4])
                pri_score = _priority_score(k_pris + r_pris)

                primary_reading = readings[0]
                kanji_targets = kanjis if kanjis else [""]
                for k_form in kanji_targets:
                    for r_form in readings[:3]:
                        batch.append(
                            (
                                ent_seq,
                                k_form,
                                r_form,
                                _kata_to_hira(r_form),
                                pos_str,
                                short,
                                all_g,
                                pri_score + (5 if r_form == primary_reading else 0),
                            )
                        )
                        total_rows += 1

            if len(batch) >= 5000:
                conn.executemany(
                    """
                    INSERT INTO entries (ent_seq, kanji, reading, reading_hira, pos, short_gloss, all_glosses, priority)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    batch,
                )
                batch.clear()

            elem.clear()

    if batch:
        conn.executemany(
            """
            INSERT INTO entries (ent_seq, kanji, reading, reading_hira, pos, short_gloss, all_glosses, priority)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            batch,
        )

    print("Creating indexes on kanji, reading, reading_hira ...")
    conn.execute("CREATE INDEX idx_entries_kanji ON entries(kanji)")
    conn.execute("CREATE INDEX idx_entries_reading ON entries(reading)")
    conn.execute("CREATE INDEX idx_entries_reading_hira ON entries(reading_hira)")
    conn.commit()
    conn.close()

    if db_path.exists():
        db_path.unlink()
    tmp_db.replace(db_path)
    return total_rows


def main() -> None:
    gz_cache = MODELS_DIR / "JMdict_e.gz"
    download_jmdict_gz(gz_cache)
    count = build_database(gz_cache, JMDICT_DB)
    print(f"Built JMdict SQLite DB at {JMDICT_DB} with {count:,} indexed rows.")


if __name__ == "__main__":
    main()
