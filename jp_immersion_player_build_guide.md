# JP Immersion Player — Local Build Guide

A 100% local, zero-cloud-cost Japanese immersion software that plays YouTube videos with a synchronized phrase-card feed below:
- **Top pane:** Embedded video player (YouTube IFrame API / local playback)
- **Bottom pane:** Auto-scrolling vertical sentence cards
- **Active card:** Glowing border, centered automatically during playback
- **Token rendering:** `<ruby>` furigana (hiragana above kanji), optional romaji, green active-token highlight box, tracking underline, and inline short English gloss
- **Speaking / Shadowing mode:** A–B sentence loop + local mic transcription check

---

## 1. Tech Stack (100% Local & Free)

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **Backend Server** | **FastAPI** + `uvicorn` | Local async REST API + WebSocket sync + optional static UI hosting |
| **Media Pull** | **`yt-dlp`** + **`ffmpeg`** | Downloads temporary audio (and existing captions) from YouTube URLs |
| **ASR & Timestamps** | **`faster-whisper`** (`small` or `medium`, `int8`) | Local word-level `{ start, end }` timestamps + reused for shadowing checks |
| **Japanese NLP** | **`fugashi`** + **`unidic-lite`** + **`jaconv`** + **`cutlet`** | Tokenization, lemma extraction, hiragana furigana, and romaji |
| **Offline Dictionary** | **SQLite** + **JMdict** | Instant offline lookup for short 1–2 word inline glosses |
| **Local Cache** | **SQLite** (`app_cache.db`) | Caches processed video JSON keyed by `youtube_video_id` |
| **Frontend UI** | **HTML5 / CSS3 / Vanilla JS** | YouTube IFrame API, `<ruby>` tags, `requestAnimationFrame` sync loop, `MediaRecorder` |

### Estimated Installed Footprint (CPU Build)
- **Base app + Python + `ffmpeg` + `yt-dlp`:** ~150–250 MB
- **`fugashi` + `unidic-lite` + `jaconv` + `cutlet`:** ~60–120 MB
- **Offline JMdict SQLite DB:** ~30–80 MB
- **Whisper model (`small` `int8`):** ~460 MB *(recommended MVP sweet spot)*
- **Total:** ~**800 MB – 1.2 GB** (keep installer small by downloading the Whisper model once on first launch)

---

## 2. Folder Structure


```text
jp-immersion-player/
│
├── backend/                          # Local Python Processing & FastAPI Server
│   ├── app/
│   │   ├── main.py                   # FastAPI entry point (routes + CORS + WebSocket)
│   │   ├── config.py                 # Model size, CPU/CUDA toggle, local paths
│   │   │
│   │   ├── api/
│   │   │   ├── video_routes.py       # POST /api/video/process, GET /api/video/{id}
│   │   │   ├── dict_routes.py        # GET /api/dict/lookup?word=...
│   │   │   └── shadow_routes.py      # POST /api/shadow/check
│   │   │
│   │   ├── core/
│   │   │   ├── downloader.py         # yt-dlp wrapper (audio + captions)
│   │   │   ├── transcriber.py        # faster-whisper (word_timestamps=True)
│   │   │   ├── nlp_processor.py      # fugashi + jaconv + cutlet
│   │   │   ├── dictionary.py         # SQLite JMdict lookup
│   │   │   └── shadowing.py          # Mic transcription & diff scorer
│   │   │
│   │   └── db/
│   │       ├── cache.py              # SQLite CRUD for processed videos
│   │       ├── jmdict.sqlite         # Pre-built offline dictionary
│   │       └── app_cache.db          # Auto-created local video cache
│   │
│   ├── models/
│   │   └── whisper-small/            # Downloaded once on first launch
│   │
│   ├── scripts/
│   │   └── build_jmdict_db.py        # One-time JMdict -> SQLite builder
│   │
│   └── requirements.txt
│
├── frontend/                         # Synchronized Phrase-Card UI
│   ├── index.html                    # Video pane + phrase-card feed + controls
│   ├── css/
│   │   └── styles.css                # Dark theme, glowing active card, green token box, <ruby>
│   ├── js/
│   │   ├── api.js                    # Fetch/WebSocket client -> http://127.0.0.1:8000
│   │   ├── player.js                 # YouTube IFrame API wrapper
│   │   ├── cards.js                  # <ruby> renderer, green gloss box & auto-scroll sync
│   │   └── shadowing.js              # MediaRecorder capture + A–B loop
│   └── assets/
│       └── icons/
│
└── BUILD_GUIDE.md
```

---

## 3. Data Contract (Backend → Frontend JSON)

Every processed YouTube video is cached in `app_cache.db` and served in this format:

```json
{
  "video_id": "abc123XYZ",
  "title": "Sample Japanese Video",
  "sentences": [
    {
      "id": 0,
      "start": 1.12,
      "end": 4.35,
      "translation_en": "I am studying Japanese every day.",
      "tokens": [
        {
          "surface": "毎日",
          "hiragana": "まいにち",
          "romaji": "mainichi",
          "lemma": "毎日",
          "gloss": "every day",
          "start": 1.12,
          "end": 1.85
        },
        {
          "surface": "日本語",
          "hiragana": "にほんご",
          "romaji": "nihongo",
          "lemma": "日本語",
          "gloss": "Japanese",
          "start": 1.86,
          "end": 2.65
        }
      ]
    }
  ]
}
```

---

## 4. Backend Setup (FastAPI)

### Step 1: Create `backend/requirements.txt`

```text
fastapi>=0.115.0
uvicorn[standard]>=0.30.0
python-multipart>=0.0.9
yt-dlp>=2024.10.0
faster-whisper>=1.0.3
fugashi>=1.3.2
unidic-lite>=1.0.8
jaconv>=0.3.4
cutlet>=0.3.0
```

### Step 2: Install Dependencies

```bash
cd backend
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

*(Ensure `ffmpeg` is installed and available on your system `PATH`.)*

### Step 3: `backend/app/main.py`

```python
from pathlib import Path
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import video_routes, dict_routes, shadow_routes

app = FastAPI(title="JP Immersion Player API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5500",
        "http://localhost:5500",
        "http://127.0.0.1:3000",
        "http://localhost:3000",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
def health_check():
    return {"status": "ok", "engine": "fastapi"}

app.include_router(video_routes.router, prefix="/api/video", tags=["video"])
app.include_router(dict_routes.router, prefix="/api/dict", tags=["dictionary"])
app.include_router(shadow_routes.router, prefix="/api/shadow", tags=["shadowing"])

@app.websocket("/ws/sync")
async def sync_socket(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            payload = await websocket.receive_json()
            await websocket.send_json({"ack": True, "payload": payload})
    except WebSocketDisconnect:
        pass

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/ui", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
```

### Step 4: Core NLP & Transcription (`backend/app/core/nlp_processor.py`)

```python
import fugashi
import jaconv
import cutlet

tagger = fugashi.Tagger()
katsu = cutlet.Cutlet()

def analyze_word(surface: str) -> dict:
    """Return hiragana reading, romaji, and dictionary lemma for a token."""
    hiragana_parts = []
    lemmas = []
    for word in tagger(surface):
        kana = word.feature.kana if word.feature.kana else word.surface
        hiragana_parts.append(jaconv.kata2hira(kana))
        lemmas.append(word.feature.lemma if word.feature.lemma else word.surface)

    return {
        "surface": surface,
        "hiragana": "".join(hiragana_parts),
        "romaji": katsu.romaji(surface).strip().lower(),
        "lemma": "".join(lemmas),
    }
```

---

## 5. Frontend Sync & Rendering Strategy

1. **YouTube IFrame API (`player.js`):** Load the video ID in the top pane and expose `getCurrentTime()`.
2. **HTML `<ruby>` Furigana (`cards.js`):**
   ```html
   <span class="token" data-start="1.86" data-end="2.65">
     <span class="romaji">nihongo</span>
     <ruby>日本語<rt>にほんご</rt></ruby>
     <span class="gloss">Japanese</span>
   </span>
   ```
3. **Sync Loop (`requestAnimationFrame`):**
   - Poll `player.getCurrentTime()`.
   - Find the active sentence card (`start <= currentTime <= end`), add `.active-card`, and call `scrollIntoView({ behavior: "smooth", block: "center" })`.
   - Find the active token inside that card and toggle `.active-token` (green border + tracking underline + reveal `.gloss`).
4. **Toggles:** Provide simple buttons for **Furigana On/Off**, **Romaji On/Off**, **A–B Sentence Loop**, and **Mic Shadowing**.

---

## 6. Running the App Locally

From `backend/`:

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

- **Health Check:** `http://127.0.0.1:8000/health`
- **API Docs (Swagger):** `http://127.0.0.1:8000/docs`
- **Built-in UI Mount:** `http://127.0.0.1:8000/ui`

---

## 7. Build Order Checklist

- [ ] **Phase 1:** Wire `downloader.py` (`yt-dlp`) → `transcriber.py` (`faster-whisper`) → `nlp_processor.py` (`fugashi`, `jaconv`, `cutlet`) and verify JSON output.
- [ ] **Phase 2:** Run `build_jmdict_db.py` once to create `jmdict.sqlite` and attach short English `gloss` values to every token.
- [ ] **Phase 3:** Build `frontend/` dark-mode phrase-card feed with glowing active card, `<ruby>` hiragana, romaji toggle, and green active-token highlight.
- [ ] **Phase 4:** Add `shadow_routes.py` + `shadowing.js` for A–B looping and local mic comparison using the same loaded Whisper model.