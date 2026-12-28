# JP Immersion Player

**Live App (Vercel):** https://japanese-learning-tool-alpha.vercel.app/

![JP Immersion Player Preview](docs/preview.jpg)

An interactive Japanese language immersion video player that turns any YouTube video or local video/audio file into a synchronized study feed with word-level timing, `<ruby>` furigana, romaji, offline JMdict word glosses, A–B sentence looping, and pronunciation shadowing checks.

---

## How to Use It

1. Open **https://japanese-learning-tool-alpha.vercel.app/** (or `http://127.0.0.1:8000/ui/` when running locally).
2. Confirm the top-left badge shows **`Groq Whisper • JMdict`** (or `Local • CPU • JMdict`).
   - If you're self-hosting your own backend, click **⚙ Engine** in the top-right and paste your **Backend Server URL** (plus optional `GROQ_API_KEY`).
3. Paste any Japanese **YouTube URL** in the top bar and click **Load**, or click **Upload Video** / **Demo Video**.
4. Click any **sentence card** or **word token** to seek directly and inspect full JMdict dictionary definitions; use **A–B** (`L`) and **🎙 Shadow** (`S`) to practice speaking.

---

## Models & Engines Used

| Component | Model / Engine | Purpose |
| :--- | :--- | :--- |
| **Cloud Speech-to-Text (Primary)** | Groq **`whisper-large-v3-turbo`** *(auto-fallback: **`whisper-large-v3`**)* | Fast Japanese transcription with word-level `[start, end]` timestamps |
| **Cloud Sentence Translation** | Groq **`qwen/qwen3.8-27b`** *(auto-fallback: **`openai/gpt-oss-20b`**, **`openai/gpt-oss-120b`**)* | 1-to-1 natural English translations for phrase cards when YouTube EN captions aren't present |
| **Offline Speech-to-Text & Translation** | **`faster-whisper` (`small`, `int8`)** via CTranslate2 | 100% local/offline fallback for ASR, local translation, and mic shadowing |
| **Japanese Tokenizer & Romaji** | **`fugashi`** + **`unidic-lite`** + **`cutlet`** + **`jaconv`** *(fallback: **`janome`**)* | Sentence-level morphological analysis, hiragana `<ruby>` readings, lemmas, and romaji |
| **Offline Dictionary** | **`JMdict`** (`JMdict_e.gz` → SQLite `jmdict.sqlite`, ~331k entries) | Instant offline 1–2 word inline glosses and multi-sense word inspector |

---

## What We Are Trying to Do

Learning Japanese from native videos is hard when subtitles only show raw text or disappear too quickly. **JP Immersion Player** bridges that gap by pairing a video player with an auto-scrolling, interactive phrase-card feed below:

- **Watch & follow word-by-word:** As the video plays, the active sentence card glows and auto-centers while each spoken word lights up in real time.
- **Read comfortably at any level:** Toggle `<ruby>` furigana, romaji, short inline English glosses, and full sentence translations on or off.
- **Practice speaking (Shadowing):** Loop any sentence (`A–B`) and record your voice to get an instant kana-normalized pronunciation score and word-by-word feedback.
- **Zero-cost, self-hostable stack:** Runs 100% locally on your PC (`faster-whisper`) or super-fast via the free Groq Whisper API tier on lightweight servers (including Android Termux + Ubuntu `proot-distro` behind a Cloudflare Tunnel).

---

## What We Built

### 1. Frontend (`frontend/`) — Hosted on Vercel
- **Unified Video Player ([player.js](frontend/js/player.js)):** Supports YouTube IFrame API, uploaded local videos/audio (`<video>`), and an automatic/1-click **Fix Video** MP4 stream fallback when YouTube embeds are blocked.
- **Synchronized Phrase-Card Feed ([cards.js](frontend/js/cards.js), [styles.css](frontend/css/styles.css)):**
  - `requestAnimationFrame` sync loop with smooth centered auto-scroll and manual-scroll recenter pill.
  - Glowing coral active card border + green active-token highlight box with tracking underline.
  - Click any card or word to seek directly and inspect full JMdict dictionary senses.
- **Study & Shadowing Tools ([shadowing.js](frontend/js/shadowing.js), [app.js](frontend/js/app.js)):**
  - Playback speed control (`0.5x`–`1.5x`), A–B sentence loop (`L`), toggles for Furigana (`F`), Romaji (`R`), Gloss (`G`), English translation, and `MediaRecorder` mic shadowing (`S`).
- **Dynamic Backend Configuration ([api.js](frontend/js/api.js), [build-env.mjs](frontend/build-env.mjs), [vercel.json](frontend/vercel.json)):**
  - Reads `API_BASE_URL` from Vercel Environment Variables / `frontend/.env` during build (`config.js`), or can be changed live in the UI via **⚙ Engine → Backend Server URL**.

### 2. Backend (`backend/`) — FastAPI + Dual ASR + Offline Dictionary
- **FastAPI Server ([main.py](backend/app/main.py)):** REST API, WebSocket sync endpoint (`/ws/sync`), configurable CORS (`CORS_ORIGINS`), health check (`/health`), and optional static `/ui/` mount.
- **YouTube & Media Pipeline ([downloader.py](backend/app/core/downloader.py), [video_routes.py](backend/app/api/video_routes.py)):**
  - Extracts compact audio (`<=70 kbps` `.m4a`/`.webm`, `<23 MB`) via `yt-dlp` with `--force-ipv4`, Node.js JS-challenge solving, multi-client fallback (`default` → `android_vr` → `tv` → `web_safari`), and best-effort English subtitle fetching.
  - Background job endpoints (`POST /api/video/process-async` + `GET /api/video/job/{job_id}`) with per-video locking so long (35+ min) videos never hit Cloudflare's 100s timeout or `.part` race conditions.
  - HTTP `206` Range media streaming (`/api/video/media/{video_id}`) for local uploads and blocked-embed YouTube MP4 fallback.
  - **Automatic cleanup:** Deletes temporary YouTube audio/subtitle/info files immediately after transcription, and removes previous videos' cached records and downloaded files when switching to another video.
- **Speech Recognition & Translation ([transcriber.py](backend/app/core/transcriber.py), [groq_client.py](backend/app/core/groq_client.py)):**
  - **Groq Cloud Mode (Fast):** Uploads `<23 MB` audio directly with `0s` `ffmpeg` re-encoding to `whisper-large-v3-turbo` (with automatic fallback to `whisper-large-v3` on hourly rate limits), then batch-translates sentences via `qwen/qwen3.8-27b` (`openai/gpt-oss-20b` / `120b` fallback).
  - **Local Offline Mode:** `faster-whisper` (`small`, `int8` CPU or CUDA with automatic CPU fallback) for transcription and local translation.
- **Japanese NLP & Offline JMdict ([nlp_processor.py](backend/app/core/nlp_processor.py), [dictionary.py](backend/app/core/dictionary.py), [build_jmdict_db.py](backend/scripts/build_jmdict_db.py)):**
  - Contextual tokenization via `fugashi` (`unidic-lite`) + `cutlet` + `jaconv`, with automatic pure-Python `janome` fallback for Termux/ARM environments.
  - Honorific prefix merging (`お`/`ご` + noun, e.g., `お腹`, `お水`) and character-span timestamp alignment.
  - Prebuilt SQLite dictionary (`jmdict.sqlite`, ~331k indexed rows from `JMdict_e.gz`) for instant inline glosses and full word lookups.
- **Mic Shadowing Scorer ([shadowing.py](backend/app/core/shadowing.py), [shadow_routes.py](backend/app/api/shadow_routes.py)):**
  - Transcribes user recordings via Groq or local Whisper and scores hiragana similarity + per-token match chips.

---

## Project Structure

```text
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI app, CORS, /health, /ui mount
│   │   ├── config.py               # Paths, env settings, Groq/local mode, ffmpeg/yt-dlp discovery
│   │   ├── api/
│   │   │   ├── video_routes.py     # /process, /process-async, /job/{id}, /upload, /media/{id}
│   │   │   ├── dict_routes.py      # /api/dict/status, /api/dict/lookup
│   │   │   ├── shadow_routes.py    # /api/shadow/check
│   │   │   └── settings_routes.py  # /api/settings/ (Groq key & ASR mode)
│   │   ├── core/
│   │   │   ├── downloader.py       # yt-dlp + ffmpeg media & subtitle pipeline
│   │   │   ├── groq_client.py      # Groq Whisper ASR + LLM translation + stream-copy chunker
│   │   │   ├── transcriber.py      # Unified Groq / faster-whisper phrase builder
│   │   │   ├── nlp_processor.py    # fugashi/cutlet (or janome) tokenization & gloss alignment
│   │   │   ├── dictionary.py       # SQLite JMdict lookup & short gloss cleaner
│   │   │   └── shadowing.py        # Mic audio transcription & diff scorer
│   │   └── db/
│   │       └── cache.py            # SQLite cache (app_cache.db)
│   ├── scripts/
│   │   └── build_jmdict_db.py      # Downloads JMdict_e.gz and builds jmdict.sqlite
│   ├── Dockerfile                  # Production Linux/cloud container
│   ├── requirements.txt            # Full desktop/local dependencies (includes faster-whisper)
│   ├── requirements-cloud.txt      # Lightweight server dependencies (Groq + fugashi)
│   └── requirements-termux.txt     # Pure-Python Termux dependencies (Groq + janome)
├── frontend/
│   ├── index.html
│   ├── css/styles.css
│   ├── js/                         # api.js, player.js, cards.js, shadowing.js, app.js
│   ├── config.js                   # Generated backend API_BASE config
│   ├── build-env.mjs               # Injects API_BASE_URL into config.js on Vercel/local builds
│   └── vercel.json                 # Vercel static build config
└── start.ps1                       # Windows local launcher
```

---

## How the Backend Runs

### Option A: Windows (Local PC)
1. Create a virtual environment and install dependencies inside `backend/`:
   ```powershell
   cd backend
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   python scripts/build_jmdict_db.py
   ```
2. Optional — enable fast Groq Whisper mode by creating `backend\.env`:
   ```env
   GROQ_API_KEY=gsk_your_key_here
   ASR_ENGINE=auto
   ```
3. Launch from the project root:
   ```powershell
   .\start.ps1
   ```
   Open **http://127.0.0.1:8000/ui/** (API docs at **http://127.0.0.1:8000/docs**).

### Option B: Android Termux + Ubuntu (`proot-distro`) + Cloudflare Tunnel
Used to host the backend persistently on an Android device (~110–170 MB RAM in Groq mode):

1. **In Termux:**
   ```bash
   termux-wake-lock
   pkg update && pkg upgrade -y
   pkg install proot-distro tmux cloudflared -y
   proot-distro install ubuntu
   proot-distro login ubuntu
   ```
2. **Inside Ubuntu:**
   ```bash
   apt update && apt install -y python3 python3-venv python3-pip python3-dev ffmpeg nodejs git mecab libmecab-dev build-essential
   cd /data/data/com.termux/files/home/apps/<your-repo>/backend
   python3 -m venv .venv-ubuntu
   source .venv-ubuntu/bin/activate
   pip install -r requirements-cloud.txt
   python scripts/build_jmdict_db.py
   ```
   Create `backend/.env` with `GROQ_API_KEY=...` and `ASR_ENGINE=groq`, then start inside `tmux`:
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port 8000 2>&1 | tee -a ~/backend.log
   ```
3. **Expose via Cloudflare Tunnel (second `tmux` window):**
   ```bash
   cloudflared tunnel --url http://127.0.0.1:8000 --metrics 127.0.0.1:20241 --logfile ~/tunnel.log
   ```

### Option C: Docker (Cloud Server / VPS / Render / Railway)
Build and run from `backend/`:
```bash
docker build -t jp-immersion-backend .
docker run -p 8000:8000 -e GROQ_API_KEY=gsk_... -e ASR_ENGINE=groq jp-immersion-backend
```

---

## Deploying the Frontend on Vercel

1. Import the repository at [vercel.com/new](https://vercel.com/new) with **Root Directory** set to `frontend`.
2. Add Environment Variable:
   - **`API_BASE_URL`** = `https://your-backend-tunnel-or-server-url`
3. Deploy — [vercel.json](frontend/vercel.json) runs `node build-env.mjs` to generate `config.js` automatically. You can also update the backend URL anytime inside the app via **⚙ Engine → Backend Server URL**.

---

## Key Backend Endpoints

| Method & Path | Purpose |
| :--- | :--- |
| `GET /health` | Server status, active ASR engine (`groq` / `local`), device, and JMdict readiness |
| `POST /api/video/process-async` | Starts background YouTube download + transcription + NLP job |
| `GET /api/video/job/{job_id}` | Polls job stage/result (prevents proxy/tunnel timeouts on long videos) |
| `POST /api/video/process` | Synchronous YouTube processing |
| `POST /api/video/upload` | Upload and process local video/audio files |
| `POST /api/video/youtube-video/{video_id}` | Downloads/caches MP4 fallback when YouTube IFrame embedding is blocked |
| `GET /api/video/media/{video_id}` | HTTP `206` Range media streaming |
| `GET /api/dict/lookup` | Offline JMdict word lookup + reading/lemma analysis |
| `POST /api/shadow/check` | Transcribes mic audio and scores pronunciation against target sentence |
| `GET / POST /api/settings/` | View/save `GROQ_API_KEY` and `ASR_ENGINE` |
