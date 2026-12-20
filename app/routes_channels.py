"""Webhook routes for Telegram, Discord and WhatsApp (LINE lives in main.py; email is polled)."""
from __future__ import annotations

import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from . import db as _db
from .channels import discord, telegram, whatsapp

router = APIRouter()


def _session():
    return _db.SessionLocal()


@router.post("/webhooks/telegram")
async def telegram_webhook(request: Request):
    if not telegram.verify_secret(request.headers.get("x-telegram-bot-api-secret-token")):
        return PlainTextResponse("bad secret", status_code=400)
    try:
        update = json.loads(await request.body())
    except ValueError:
        return PlainTextResponse("bad json", status_code=400)
    db = _session()
    try:
        telegram.handle_update(db, update)
    finally:
        db.close()
    return JSONResponse({"ok": True})


@router.post("/webhooks/discord")
async def discord_webhook(request: Request):
    body = await request.body()
    if not discord.verify_signature(body, request.headers.get("x-signature-ed25519"),
                                    request.headers.get("x-signature-timestamp")):
        return PlainTextResponse("invalid request signature", status_code=401)
    try:
        payload = json.loads(body)
    except ValueError:
        return PlainTextResponse("bad json", status_code=400)
    if payload.get("type") == 1:
        return JSONResponse({"type": 1})
    db = _session()
    try:
        return JSONResponse(discord.handle_interaction(db, payload))
    finally:
        db.close()


@router.get("/webhooks/whatsapp")
async def whatsapp_verify(request: Request):
    q = request.query_params
    ch = whatsapp.verify_challenge(q.get("hub.mode"), q.get("hub.verify_token"), q.get("hub.challenge"))
    if ch is None:
        return PlainTextResponse("forbidden", status_code=403)
    return PlainTextResponse(ch)


@router.post("/webhooks/whatsapp")
async def whatsapp_webhook(request: Request):
    body = await request.body()
    if not whatsapp.verify_signature(body, request.headers.get("x-hub-signature-256")):
        return PlainTextResponse("bad signature", status_code=400)
    try:
        payload = json.loads(body)
    except ValueError:
        return PlainTextResponse("bad json", status_code=400)
    db = _session()
    try:
        whatsapp.handle_webhook(db, payload)
    finally:
        db.close()
    return JSONResponse({"ok": True})
