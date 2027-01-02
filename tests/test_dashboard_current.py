"""Snapshot totals, dated flows and independent daily evidence for Overview."""

from decimal import Decimal

import pytest
from sqlalchemy import text

from src.dashboard.database import open_database
from src.dashboard.demo_marks import seed_marks
from src.dashboard.reports import Reports, seed_demo


@pytest.fixture
def snapshot():
    engine = open_database()
    try:
        seed_demo(engine)
        seed_marks(engine)
        yield engine
    finally:
        engine.dispose()


def overview(engine, account=0):
    reports = Reports.load(engine)
    data = reports.context(account, reports.through)
    reports.overview(data)
    return data


def test_snapshot_chart_opens_at_verified_close_and_steps_only_on_flows(snapshot):
    household = overview(snapshot)
    assert household["ytd"].opening == Decimal(351500)
    assert household["ytd"].contributions == 1500
    assert household["ytd"].gain == 3531
    assert household["ranges"]["YTD"] == "2026-12-31"
    assert household["ranges"]["1M"] == "2026-12-15"
    points = {p["date"]: p for p in household["chart"]}
    assert Decimal(points["2026-12-31"]["value"]) == household["ytd"].opening
    assert Decimal(points["2027-01-15"]["net"]) == household["lifetime"].contributions
    assert [p["date"] for p in points.values() if p["year"] == 2027 and p["steps"]] == [
        "2027-01-05",
        "2027-01-12",
    ]
    margin = overview(snapshot, 3)
    assert "1M" not in margin["ranges"]
    assert margin["ytd"].contributions == -500
    assert margin["day_change"] == -168
    assert sum(v for _, v in margin["mix"]) == margin["value"]
    assert margin["total"] == household["value"]
    assert overview(snapshot, 4)["day_change"] is None


def test_uncertain_cash_flows_do_not_overstate_gains(snapshot):
    with snapshot.begin() as db:
        db.execute(text("UPDATE activity SET currency='USD' WHERE type='Deposits'"))
    data = overview(snapshot)
    assert data["value"] == 356531 and data["ytd"] is None
    assert "YTD" not in data["ranges"] and data["chart"][-1]["date"] == "2026-12-31"
    assert overview(snapshot, 3)["ytd"] is not None


def test_partial_or_inconsistent_holdings_cannot_be_presented_as_current(snapshot):
    with snapshot.begin() as db:
        db.execute(text("UPDATE account_valuation SET cash_cad='1' WHERE account_id=1"))
    with pytest.raises(ValueError, match="reconcile"):
        Reports.load(snapshot)


def test_transit_and_stale_savings_offset_reconcile_once(snapshot):
    with snapshot.begin() as db:
        db.exec_driver_sql("""
            UPDATE valuation
            SET total_cad='356581',transfers_json='[{"in_transit_cad":100,"source_offset_cad":50}]'
            WHERE id=(SELECT max(id) FROM valuation)
        """)
    household = overview(snapshot)
    assert household["total"] == 356581
    assert sum(value for _, value in household["mix"]) == household["total"]
    assert household["ytd"] is None
    margin = overview(snapshot, 3)
    assert margin["value"] == 58416 and margin["total"] == household["total"]
