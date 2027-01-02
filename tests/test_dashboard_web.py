"""Exercise local private access and synthetic reports without a live identity."""

import csv
import re
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from src.dashboard import web
from src.dashboard.database import open_database
from src.dashboard.local_login import COOKIE, IDLE, LIFETIME, ORIGIN, LocalLogin


def test_demo_cannot_switch_to_private_data():
    with patch.object(web, "read_snapshot", side_effect=AssertionError):
        app = web.create_app(demo=True)
    with TestClient(app, base_url=ORIGIN) as client:
        response = client.get("/overview?account=3&demo=false")
        assert "Demo · Fictional data" in response.text
        assert "Account growth" in response.text
        assert "Household total" in response.text and "Alex · TFSA" in response.text
        assert client.get("/overview?account=99").status_code == 404
        assert client.get("/auth/google").status_code == 404
        rows = list(
            csv.DictReader(
                client.get(
                    "/transactions?account=3&year=2026&download=true"
                ).text.splitlines()
            )
        )
        assert len(rows) == 1 and rows[0]["Amount CAD"] == "-900"
        assert client.get("/transactions?year=1990&download=true").status_code == 404
        assert web.csv_label(" =1+1").startswith("'")


@pytest.fixture
def private(monkeypatch):
    login = LocalLogin("example-id", "example-secret", "allowed")
    monkeypatch.setattr(web.LocalLogin, "from_settings", lambda: login)
    engine = open_database()
    web.seed_demo(engine)
    monkeypatch.setattr(web, "read_snapshot", lambda: engine)
    with TestClient(web.create_app(), base_url="https://localhost:8010") as client:
        yield client, login


def sign_in(client, login, subject="allowed", verified=True):
    claims = {
        "sub": subject,
        "email_verified": verified,
        "email": "example@example.invalid",
    }
    with patch.object(
        login.google,
        "authorize_access_token",
        new=AsyncMock(return_value={"id_token": "mock", "userinfo": claims}),
    ):
        return client.get("/auth/google/callback", follow_redirects=False)


def test_private_reports_require_an_approved_google_session(private):
    client, login = private
    for page in ("overview", "performance", "transactions"):
        assert "Continue with Google" in client.get("/" + page + "?demo=true").text
        assert client.get("/" + page + "?download=true").status_code == 401
    assert sign_in(client, login, "unapproved").headers["location"] == "/?signin=denied"
    assert (
        sign_in(client, login, verified=False).headers["location"] == "/?signin=denied"
    )
    assert not login.sessions
    response = sign_in(client, login)
    flags = response.headers["set-cookie"].lower()
    assert "httponly" in flags and "secure" in flags and "max-age" not in flags
    token = client.cookies.get(COOKIE)
    page = client.get("/overview")
    assert (
        "Local development" in page.text and "no-store" in page.headers["cache-control"]
    )
    csrf = re.search(r'name="csrf" value="([^"]+)"', page.text)[1]
    assert client.post("/auth/logout", data={"csrf": csrf}).status_code == 403
    headers = {"origin": ORIGIN}
    assert (
        client.post(
            "/auth/logout", headers=headers, data={"csrf": "invalid"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/auth/logout", headers=headers, data={"csrf": csrf}, follow_redirects=False
        ).status_code
        == 303
    )
    assert not login.sessions
    assert (
        client.get("/auth/session", headers={"cookie": f"{COOKIE}={token}"}).status_code
        == 401
    )


def test_private_deadlines_exclude_automatic_requests(private):
    client, login = private
    with patch("src.dashboard.local_login.time", return_value=0) as clock:
        sign_in(client, login)
        clock.return_value = IDLE - 1
        assert client.get("/auth/session").json()["remaining"] == 1
        clock.return_value = IDLE
        assert client.get("/auth/session").status_code == 401
        sign_in(client, login)
        for days in (6, 12, 18, 24, 29):
            clock.return_value = IDLE + days * 86400
            assert client.get("/performance?download=true").status_code == 200
        clock.return_value = IDLE + LIFETIME
        assert client.get("/performance?download=true").status_code == 401


def test_missing_configuration_cannot_open_private_data(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    with (
        patch.object(web, "read_snapshot", side_effect=AssertionError),
        pytest.raises(SystemExit, match="Google"),
    ):
        web.create_app()
