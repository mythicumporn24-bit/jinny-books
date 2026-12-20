"""App entry point: uvicorn app.main:app"""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .config import BASE_DIR, settings
from .db import SessionLocal, init_db

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="Books", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")


@app.on_event("startup")
def _startup() -> None:
    init_db()
    if settings.enable_scheduler:
        try:
            from .scheduler import start
            start()
        except ImportError:
            pass


@app.on_event("shutdown")
def _shutdown() -> None:
    try:
        from .scheduler import shutdown
        shutdown()
    except ImportError:
        pass


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.post("/webhooks/line")
async def line_webhook(request: Request):
    from .channels import line
    body = await request.body()
    if not line.verify_signature(body, request.headers.get("x-line-signature", "")):
        return PlainTextResponse("bad signature", status_code=400)
    db = SessionLocal()
    try:
        line.handle_webhook(db, await request.json())
    finally:
        db.close()
    return JSONResponse({"ok": True})


# Other messaging apps (Telegram, Discord, WhatsApp, email) and the web dashboard
for _mod in ("routes_channels", "web_cash", "web"):
    try:
        _m = __import__(f"app.{_mod}", fromlist=["router"])
        app.include_router(_m.router)
    except ImportError as e:  # pragma: no cover
        logging.getLogger(__name__).warning("module %s not loaded: %s", _mod, e)
