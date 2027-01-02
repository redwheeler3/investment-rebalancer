"""Google sign-in for a single local developer. Sessions end when the server stops."""

import json
import secrets
from dataclasses import dataclass
from hashlib import sha256
from time import time
from urllib.parse import parse_qs

from authlib.integrations.base_client import OAuthError
from authlib.integrations.starlette_client import OAuth
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from httpx2 import HTTPError
from joserfc.errors import JoseError
from starlette.middleware.sessions import SessionMiddleware

from src.dashboard.snapshot import local_folder

ORIGIN = "http://localhost:8010"
CALLBACK = ORIGIN + "/auth/google/callback"
COOKIE = "finance_local_session"
IDLE = 7 * 86400
LIFETIME = 30 * 86400


@dataclass
class Session:
    email: str
    csrf: str
    created: float
    touched: float


def google_client(client_id: str, client_secret: str):
    return OAuth().register(
        "google",
        client_id=client_id,
        client_secret=client_secret,
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email", "code_challenge_method": "S256"},
    )


def install_google(app: FastAPI, google, verified):
    # The short-lived signed cookie holds only the OAuth transaction.
    app.add_middleware(
        SessionMiddleware,
        secret_key=secrets.token_urlsafe(32),
        session_cookie="finance_local_oauth",
        max_age=600,
        path="/auth",
        https_only=True,
    )

    @app.get("/auth/google")
    async def login(request: Request, remember: bool = False):
        request.session.clear()
        request.session["remember"] = remember
        return await google.authorize_redirect(
            request, CALLBACK, prompt="select_account"
        )

    @app.get("/auth/google/callback")
    async def callback(request: Request):
        try:
            token = await google.authorize_access_token(request)
            profile = token.get("userinfo") if token.get("id_token") else None
        except (OAuthError, JoseError, HTTPError, ValueError):
            return RedirectResponse("/?signin=failed", 303)
        finally:
            remember = request.session.get("remember", False)
            request.session.clear()
        if (
            not profile
            or not profile.get("sub")
            or profile.get("email_verified") is not True
            or not profile.get("email")
        ):
            return RedirectResponse("/?signin=denied", 303)
        return verified(request, profile, remember)


class LocalLogin:
    """Authorize one explicitly configured Google subject, never an email address."""

    def __init__(self, client_id: str, client_secret: str, subject: str):
        if not all((client_id, client_secret, subject)):
            raise ValueError("Incomplete Google configuration.")
        self.subject = subject
        self.sessions: dict[bytes, Session] = {}
        self.google = google_client(client_id, client_secret)

    @classmethod
    def from_settings(cls):
        try:
            settings = json.loads(
                (local_folder() / "google.json").read_text(encoding="utf-8-sig")
            )
            return cls(
                *(
                    settings[key].strip()
                    for key in ("client_id", "client_secret", "subject")
                )
            )
        except (OSError, KeyError, ValueError, TypeError, AttributeError):
            raise SystemExit(
                "Set up private Google sign-in as described in README.md or use -Demo."
            ) from None

    @staticmethod
    def key(token: str) -> bytes:
        return sha256(token.encode()).digest()

    def current(self, request: Request, *, touch: bool = True) -> Session | None:
        now = time()
        key = self.key(request.cookies.get(COOKIE, ""))
        user = self.sessions.get(key)
        if user and (now >= user.created + LIFETIME or now >= user.touched + IDLE):
            del self.sessions[key]
            return None
        if user and touch and now >= user.touched + 300:
            user.touched = now
        return user

    def install(self, app: FastAPI):
        def verified(request, profile, remember):
            if profile["sub"] != self.subject:
                return RedirectResponse("/?signin=denied", 303)
            self.sessions.pop(self.key(request.cookies.get(COOKIE, "")), None)
            now = time()
            secret = secrets.token_urlsafe(32)
            self.sessions[self.key(secret)] = Session(
                profile["email"], secrets.token_urlsafe(32), now, now
            )
            response = RedirectResponse("/", 303)
            response.set_cookie(
                COOKIE,
                secret,
                max_age=LIFETIME if remember else None,
                secure=True,
                httponly=True,
                samesite="lax",
            )
            return response

        install_google(app, self.google, verified)

        @app.post("/auth/logout")
        async def logout(request: Request):
            user = self.current(request, touch=False)
            if request.headers.get("origin") != ORIGIN or not user:
                raise HTTPException(403)
            form = parse_qs((await request.body()).decode("ascii", errors="replace"))
            if not secrets.compare_digest(
                form.get("csrf", [""])[0].encode(), user.csrf.encode()
            ):
                raise HTTPException(403)
            self.sessions.pop(self.key(request.cookies[COOKIE]), None)
            response = RedirectResponse("/", 303)
            response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="lax")
            return response

        @app.get("/auth/session")
        async def check(request: Request):
            user = self.current(request, touch=False)
            if not user:
                raise HTTPException(401)
            return {
                "remaining": max(
                    0, min(user.touched + IDLE, user.created + LIFETIME) - time()
                )
            }
