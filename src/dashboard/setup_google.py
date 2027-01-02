"""Enroll the local operator through Google without opening a financial snapshot."""

import argparse
import json
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse, RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from src.dashboard.local_login import CALLBACK, ORIGIN, google_client, install_google
from src.dashboard.snapshot import local_folder


def setup(path: Path):
    destination = local_folder() / "google.json"
    if destination.exists():
        raise SystemExit("Local Google sign-in is already configured.")
    try:
        web = json.loads(path.read_text(encoding="utf-8-sig"))["web"]
        client_id = web["client_id"].strip()
        secret = web["client_secret"].strip()
        if not client_id or not secret or CALLBACK not in web["redirect_uris"]:
            raise ValueError
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise SystemExit(
            f"Use a dedicated Google web client JSON with this redirect URI: {CALLBACK}"
        ) from None

    app = FastAPI(openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost"])
    server = uvicorn.Server(
        uvicorn.Config(
            app, host="127.0.0.1", port=8010, proxy_headers=False, access_log=False
        )
    )
    identity = {}

    @app.get("/")
    async def home(signin: str = ""):
        if signin:
            return PlainTextResponse(
                "Google sign-in failed. Reopen the local setup link to retry."
            )
        return RedirectResponse("/auth/google")

    def verified(request, profile, remember):
        if not identity:
            identity.update(email=profile["email"], subject=profile["sub"])
            server.should_exit = True
        return PlainTextResponse(
            "Google identity verified. Confirm the account in the local terminal.",
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )

    install_google(app, google_client(client_id, secret), verified)
    print(f"Open {ORIGIN} and choose your Google account.", flush=True)
    server.run()
    if not identity:
        raise SystemExit("Setup cancelled.")
    # A sign-in from another browser on this machine must never grant access by itself.
    if (
        input(f"Allow {identity['email']} to view this snapshot? Type yes: ").strip()
        != "yes"
    ):
        raise SystemExit("No account was saved.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8") as out:
        json.dump(
            {
                "client_id": client_id,
                "client_secret": secret,
                "subject": identity["subject"],
            },
            out,
        )
    print("Local sign-in configured. Run ./dev.ps1 to start the dashboard.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", type=Path)
    setup(parser.parse_args().client)
