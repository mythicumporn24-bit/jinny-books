"""Channel-neutral messages. The bot builds these; each messaging app adapter turns them into its own format."""
from __future__ import annotations


def text(msg: str, choices: list[tuple[str, str]] | None = None) -> dict:
    """A text message. choices = (label, action data) shown as tap-able buttons."""
    return {"type": "text", "text": msg, "choices": list(choices or [])}


def card(title: str, lines: list[str], buttons: list[tuple[str, str]] | None = None,
         link: tuple[str, str] | None = None) -> dict:
    """A small card: title, lines, action buttons and an optional web link (label, url)."""
    return {"type": "card", "title": title, "lines": list(lines), "buttons": list(buttons or []), "link": link}


def as_plain(msg: dict) -> str:
    """Fallback rendering for channels without rich messages (email, SMS)."""
    if msg["type"] == "text":
        out = msg["text"]
        if msg.get("choices"):
            out += "\n" + "\n".join(f"[{i + 1}] {lbl}" for i, (lbl, _d) in enumerate(msg["choices"]))
        return out
    out = msg["title"] + "\n" + "\n".join(msg["lines"])
    if msg.get("link"):
        out += f"\n{msg['link'][0]}: {msg['link'][1]}"
    return out
