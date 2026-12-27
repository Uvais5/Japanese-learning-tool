from __future__ import annotations

import os

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from app.api import dict_routes, settings_routes, shadow_routes, video_routes
from app.config import FRONTEND_DIR, is_groq_active, resolve_device_and_compute
from app.core.dictionary import is_db_available
from app.db.cache import init_cache_db

app = FastAPI(title="JP Immersion Player API", version="0.1.0")

_raw_cors = os.getenv("CORS_ORIGINS", "*").strip()
if _raw_cors == "*":
    _cors_origins = ["*"]
    _cors_regex = None
else:
    _cors_origins = [o.strip() for o in _raw_cors.split(",") if o.strip()]
    _cors_regex = os.getenv("CORS_ORIGIN_REGEX", r"https://.*\.vercel\.app")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=_cors_regex,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup() -> None:
    init_cache_db()


@app.get("/health")
def health_check():
    device, compute_type = resolve_device_and_compute()
    return {
        "status": "ok",
        "engine": "fastapi",
        "asr_mode": "groq" if is_groq_active() else "local",
        "groq_active": is_groq_active(),
        "device": device,
        "compute_type": compute_type,
        "jmdict_ready": is_db_available(),
    }


@app.get("/", include_in_schema=False)
def root_redirect():
    return RedirectResponse(url="/ui/")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<rect width="64" height="64" rx="14" fill="#e8685d"/>'
        '<text x="32" y="44" font-size="34" text-anchor="middle" fill="#fff" font-family="sans-serif">語</text>'
        '</svg>'
    )
    return Response(content=svg, media_type="image/svg+xml")


app.include_router(video_routes.router, prefix="/api/video", tags=["video"])
app.include_router(dict_routes.router, prefix="/api/dict", tags=["dictionary"])
app.include_router(shadow_routes.router, prefix="/api/shadow", tags=["shadowing"])
app.include_router(settings_routes.router, prefix="/api/settings", tags=["settings"])


@app.websocket("/ws/sync")
async def sync_socket(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            payload = await websocket.receive_json()
            await websocket.send_json({"ack": True, "payload": payload})
    except WebSocketDisconnect:
        pass


if FRONTEND_DIR.exists():
    app.mount("/ui", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
