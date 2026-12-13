"""One shared password, stateless signed session cookie (stdlib only)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Optional

from fastapi import HTTPException, Request, Response

SESSION_COOKIE = "malka_session"
SESSION_MAX_AGE = 30 * 24 * 3600
SESSION_MESSAGE = b"malka-streaming-session"


def session_value(password: str) -> str:
    return hmac.new(
        password.encode("utf-8"), SESSION_MESSAGE, hashlib.sha256
    ).hexdigest()


class Auth:
    def __init__(self, password: str):
        if not password:
            raise ValueError("Password must not be empty")
        self._password = password
        self._password_bytes = password.encode("utf-8")
        self._cookie = session_value(password)

    def check_password(self, candidate: str) -> bool:
        # compare_digest rejects non-ASCII str; compare UTF-8 bytes instead.
        return secrets.compare_digest(
            (candidate or "").encode("utf-8"), self._password_bytes
        )

    def cookie_value(self) -> str:
        return self._cookie

    def is_authenticated(self, request: Request) -> bool:
        value: Optional[str] = request.cookies.get(SESSION_COOKIE)
        if not value:
            return False
        return secrets.compare_digest(value, self._cookie)

    def require(self, request: Request) -> None:
        if not self.is_authenticated(request):
            raise HTTPException(status_code=401, detail="Authentication required")

    def set_session(self, response: Response, request: Request) -> None:
        forwarded = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
        secure = request.url.scheme == "https" or forwarded == "https"
        response.set_cookie(
            SESSION_COOKIE,
            self._cookie,
            max_age=SESSION_MAX_AGE,
            httponly=True,
            samesite="lax",
            secure=secure,
            path="/",
        )

    def clear_session(self, response: Response) -> None:
        response.delete_cookie(SESSION_COOKIE, path="/")
