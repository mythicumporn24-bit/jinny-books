"""Signed links sent in chat: PDF downloads and one-time logins."""
from __future__ import annotations

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from .config import settings

PDF_MAX_AGE = 60 * 60 * 24 * 30   # 30 days
LOGIN_MAX_AGE = 60 * 15           # 15 minutes


def _s(salt: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.secret_key, salt=salt)


def pdf_token(doc_id: int) -> str:
    return _s("pdf").dumps(doc_id)


def pdf_link(doc) -> str:
    return f"{settings.base_url}/d/{pdf_token(doc.id)}"


def read_pdf_token(token: str) -> int | None:
    try:
        return int(_s("pdf").loads(token, max_age=PDF_MAX_AGE))
    except (BadSignature, SignatureExpired, ValueError):
        return None


def login_token(user) -> str:
    return _s("login").dumps({"u": user.id})


def login_link(user, next_page: str = "") -> str:
    url = f"{settings.base_url}/login/{login_token(user)}"
    return url + (f"?next=/{next_page}" if next_page else "")


def read_login_token(token: str) -> int | None:
    try:
        return int(_s("login").loads(token, max_age=LOGIN_MAX_AGE)["u"])
    except (BadSignature, SignatureExpired, KeyError, TypeError, ValueError):
        return None


def page_link(page: str) -> str:
    return f"{settings.base_url}/{page.lstrip('/')}"
