"""Exercise local private access and synthetic reports without a live identity."""

import csv
import json
import re
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from src.dashboard import setup_google, web
from src.dashboard.database import open_database
from src.dashboard.local_login import COOKIE, IDLE, LIFETIME, ORIGIN, LocalLogin


def test_demo_cannot_switch_to_private_data():
    with patch.object(web, "read_snapshot", side_effect=AssertionError):
        app = web.create_app(demo=True)
    with TestClient(app, base_url=ORIGIN) as client:
        response = client.get("/overview?account=3&demo=false")
        assert "Demo · Fictional data" in response.text
        assert "Account growth" in response.text
        assert "Life insurance" not in response.text
        household = client.get("/overview").text
        assert "Life insurance" in household and "$39,850.00" in household
        assert "$356,531.00" in household and "$3,531.00" in household
        assert "+$687.00" in household and "95.8%" in household
        assert "US$40.44" in response.text and "Account mix" in response.text
        assert "Household total" in response.text and "Alex · TFSA" in response.text
        assert client.get("/overview?account=99").status_code == 404
        assert client.get("/auth/google").status_code == 404
        rows = list(
            csv.DictReader(
                client.get(
                    "/transactions?kind=flows&account=3&year=2026&download=true"
                ).text.splitlines()
            )
        )
        assert len(rows) == 1 and rows[0]["Amount CAD"] == "-900"
        activity = client.get("/transactions?kind=flows&account=3&year=2026").text
        assert "1 entry · Net contributions" in activity
        assert client.get("/transactions?year=1990&download=true").status_code == 404
        household_csv = client.get("/overview?account=3&download=true").text
        directory = list(csv.DictReader(household_csv.splitlines()))
        assert len(directory) == 4
        assert directory[2]["Cash USD"] == "200" and directory[2]["Positions"] == "NTH"
        assert directory[3]["Last savings transaction"] == "2026-12-31"
        assert web.csv_label(" =1+1").startswith("'")


def test_collection_gaps_follow_account_and_posting_year_until_repaired():
    engine = open_database()
    try:
        web.seed_demo(engine)
        with engine.begin() as db:
            # Toronto Dec 31 failed. A successful empty Jan 1 and partial Jan 2 follow.
            db.execute(
                text("""
                INSERT INTO activity_read VALUES
                (1,1,'2026-01-01T05:00:00Z','2025-12-31T05:00:00Z','2026-01-01T04:59:59.999999Z','http_504'),
                (2,1,'2026-01-02T19:00:00Z','2026-01-01T05:00:00Z','2026-01-02T19:00:00Z','ok')
            """)
            )
        reports = web.Reports.load(engine)
        assert reports.transactions(0, 2025, "all")["gaps"] == ["Alex · TFSA"]
        assert not reports.transactions(2, 0, "all")["gaps"]
        assert not reports.transactions(0, 2026, "all")["gaps"]
        with engine.begin() as db:
            db.execute(
                text("""
                INSERT INTO activity_read VALUES
                (3,1,'2026-01-02T20:00:00Z','2025-12-31T05:00:00Z','2026-01-02T20:00:00Z','ok')
            """)
            )
            db.execute(text("INSERT INTO day_revision VALUES(1,3,'2026-01-01',1)"))
        reports = web.Reports.load(engine)
        assert not reports.transactions(0, 2025, "all")["gaps"]
        assert reports.transactions(1, 2026, "trades")["gaps"] == ["Alex · TFSA"]
        with engine.begin() as db:
            db.execute(
                text("""
                INSERT INTO activity_read VALUES
                (4,1,'2026-01-02T21:00:00Z','2026-01-01T05:00:00Z','2026-01-02T21:00:00Z','ok')
            """)
            )
            db.execute(text("INSERT INTO day_revision VALUES(2,4,'2026-01-01',0)"))
        assert not web.Reports.load(engine).transactions(0, 0, "all")["gaps"]
    finally:
        engine.dispose()


def test_all_activity_preserves_extra_rewards_and_excludes_broker_grants():
    engine = open_database()
    try:
        web.seed_demo(engine)
        reports = web.Reports.load(engine)
    finally:
        engine.dispose()
    day, key, _, amount = reports.entries(1)[-1]
    reward = {
        "day": day,
        "account_id": key,
        "activity_type": "Fees and rebates",
        "action": "FCH",
        "description": "REFERRAL REWARD",
        "net": amount,
        "currency": "CAD",
        "trade": False,
    }
    reports.activity = [
        reward,
        reward.copy(),
        dict(reward, activity_type="Other", action="GRT"),
    ]
    combined = reports.transactions(key, day.year, "all")
    assert [row["source"] for row in combined["rows"]] == ["Tracker", "Questrade"]
    assert combined["net"] == amount
    assert len(reports.activity) == 3


def test_other_keeps_beneficiary_and_unrecognized_records_visible():
    engine = open_database()
    try:
        web.seed_demo(engine)
        reports = web.Reports.load(engine)
    finally:
        engine.dispose()
    (record,) = (row for row in reports.activity if row["action"] == "CBR")
    record.update(account_type="Individual RESP", description="BENE: Example")
    reports.activity.append(dict(record, action="UNKNOWN", source_row=999))
    view = reports.transactions(0, 0, "all", ["other"])
    assert [row["label"] for row in view["rows"]] == [
        "Other · RESP beneficiary",
        "Other",
    ]
    assert view["counts"]["other"] == 2
    saved = csv.DictReader(
        web.csv_report("transactions", view).body.decode().splitlines()
    )
    assert [row["Action"] for row in saved] == ["CBR", "UNKNOWN"]


def test_exported_trades_use_trade_year_and_keep_settlement_and_native_amounts():
    with TestClient(web.create_app(demo=True), base_url=ORIGIN) as client:

        def export(filters):
            response = client.get("/transactions?download=true&" + filters)
            return list(csv.DictReader(response.text.splitlines()))

        (sale,) = export("kind=trades&year=2026&account=3")
        (buy,) = export("kind=trades&year=2025&account=3")
        assert sale["Action"] == "Sell" and buy["Action"] == "Buy"
        assert buy["Transaction date"] == "2025-12-31"
        assert buy["Settlement date"] == "2026-01-02"
        assert buy["Currency"] == "USD" and buy["Amount CAD"] == ""
        combined = export("account=3&year=2026")
        assert [row["Activity type"] for row in combined] == [
            "Dividend reinvestment",
            "Dividends",
            "Withdrawal",
            "Trades",
        ]
        assert (
            combined[2]["Source"] == "Tracker" and combined[2]["Amount CAD"] == "-900"
        )
        assert combined[2]["Transaction date"] == "2026-04-05"
        assert (
            export("category=dividend&category=reinvestment&security=NTH")
            == combined[:2]
        )
        assert export("category=sell&security=NTH") == [sale]
        assert export("category=dividend&account=2") == []
        assert len(export("category=journal")) == 2
        assert len(export("category=lending")) == 1
        assert client.get("/transactions?category=unknown").status_code == 422
        assert (
            "4 entries · Net contributions −$900.00"
            in client.get("/transactions?account=3&year=2026").text
        )
        assert export("kind=trades&account=2")[0]["Amount CAD"] == "-1000"
        page = client.get("/transactions?kind=trades&year=2025&account=3").text
        assert "Net contributions" not in page and buy["Transaction date"] in page
        assert buy["Number"] not in page and buy["Settlement date"] not in page


def test_performance_method_changes_returns_and_preserves_dollar_amounts():
    with TestClient(web.create_app(demo=True), base_url=ORIGIN) as client:

        def yearly(query):
            response = client.get("/performance?download=true&" + query)
            return {r["Year"]: r for r in csv.DictReader(response.text.splitlines())}

        personal = yearly("method=xirr")
        portfolio = yearly("method=twr")
        assert personal["2026"]["XIRR %"] != portfolio["2026"]["TWR %"]
        for year, row in personal.items():
            for key in (
                "Net contributions CAD",
                "Opening CAD",
                "Closing CAD",
                "Gain CAD",
            ):
                assert row[key] == portfolio[year][key]
        assert portfolio["2020"]["TWR %"] == ""
        assert portfolio["2020"]["Coverage"]
        assert portfolio["2026"]["S&P 500 (CAD) %"] == "9.300000"
        assert "S&P 500 (CAD) %" not in yearly("method=twr&account=3")["2026"]
        assert client.get("/performance?method=bad").status_code == 422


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
    for page in ("overview", "performance", "transactions", "settings"):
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
    assert "Broker coverage" in client.get("/settings").text
    assert client.get("/settings?download=true").status_code == 404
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


def test_local_enrollment_needs_verified_google_and_terminal_approval(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    client_file = tmp_path / "client.json"
    settings = {
        "client_id": "example-id",
        "client_secret": "test-only",
        "redirect_uris": [],
    }
    client_file.write_text(json.dumps({"web": settings}))
    with pytest.raises(SystemExit, match="redirect URI"):
        setup_google.setup(client_file)
    settings["redirect_uris"].append(setup_google.CALLBACK)
    client_file.write_text(json.dumps({"web": settings}))
    login = LocalLogin("example-id", "test-only", "allowed")
    monkeypatch.setattr(setup_google, "google_client", lambda *_: login.google)

    def run(server):
        with TestClient(server.config.app, base_url=ORIGIN) as client:
            assert client.get("/overview").status_code == 404
            assert sign_in(client, login, verified=False).status_code == 303
            assert not server.should_exit
            assert sign_in(client, login).status_code == 200
            assert server.should_exit

    monkeypatch.setattr(setup_google.uvicorn.Server, "run", run)
    with (
        patch("builtins.input", return_value="no"),
        pytest.raises(SystemExit, match="No account"),
    ):
        setup_google.setup(client_file)
    with patch("builtins.input", return_value="yes"):
        setup_google.setup(client_file)
    assert LocalLogin.from_settings().subject == "allowed"
    with pytest.raises(SystemExit, match="already"):
        setup_google.setup(client_file)
