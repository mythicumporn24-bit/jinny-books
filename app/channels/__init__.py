"""Messaging app connectors. Each module exposes: NAME, enabled(), push(chat_id, msgs)."""
from __future__ import annotations

import importlib
import logging

log = logging.getLogger(__name__)

CHANNELS = ["line", "telegram", "discord", "whatsapp", "email"]


def get(name: str):
    if name not in CHANNELS:
        raise KeyError(name)
    return importlib.import_module(f"app.channels.{name}")


def enabled_channels() -> list[str]:
    return [c for c in CHANNELS if get(c).enabled()]


def push_to_user(user, msgs: list[dict]) -> bool:
    """Send to the user's preferred app, falling back to any linked app, then email."""
    order = [user.preferred_channel] + [c for c in CHANNELS if c != user.preferred_channel]
    for ch in order:
        if ch == "email":
            if user.email and get("email").enabled():
                get("email").push(user.email, msgs)
                return True
            continue
        ident = user.identity(ch)
        if ident and ident.private_chat_id:
            try:
                get(ch).push(ident.private_chat_id, msgs)
                return True
            except Exception:  # noqa: BLE001
                log.exception("push via %s failed", ch)
    return False


def push_to_group(group, msgs: list[dict]) -> None:
    try:
        get(group.channel).push(group.external_id, msgs)
    except Exception:  # noqa: BLE001
        log.exception("group push failed")
