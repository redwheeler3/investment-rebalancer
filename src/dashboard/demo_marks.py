"""Fictional daily prices, a January deposit and a withdrawal for the local demo."""

from datetime import date, timedelta
from math import sin

from sqlalchemy import text

from src.dashboard.import_history import _import_read, _import_valuation, import_daily
from src.portfolio import build_allocation_snapshot_from_values


def seed_marks(engine):
    with engine.begin() as db:
        ids = dict(db.execute(text("SELECT number,id FROM broker_account")).all())
        start = date(2027, 1, 1)
        daily = []
        for offset in range(-365, 0):
            value = round(351500 + offset * 100 + sin(offset / 9) * 4200, 2)
            daily.append(
                {
                    "date": (start + timedelta(days=offset)).isoformat(),
                    "value": value,
                    "high": value + 800,
                }
            )
        import_daily(db, daily)
        for day in range(1, 16):
            stamp = f"2027-01-{day:02}T22:00:00+00:00"
            holdings = {"DEMO:40004040": 16200}
            accounts = {}
            cash = 0
            for number, kind, symbol, units, base, cad, usd in [
                (
                    "10001010",
                    "TFSA",
                    "ACME",
                    4000,
                    25,
                    1000 + (2000 if day >= 5 else 0),
                    0,
                ),
                ("20002020", "RRSP", "BOND", 1750, 100, 1000, 0),
                (
                    "30003030",
                    "Margin",
                    "NTH",
                    1000,
                    40,
                    2020 - (500 if day >= 12 else 0),
                    200,
                ),
            ]:
                price = round(base * (1 + day * 0.0008 + sin(day + units) * 0.004), 2)
                previous = round(
                    base * (1 + (day - 1) * 0.0008 + sin(day - 1 + units) * 0.004), 2
                )
                market = round(units * price, 2)
                holdings[symbol] = market * (1.4 if usd else 1)
                cash += cad
                accounts[number] = {
                    "type": kind,
                    "registration": "Individual",
                    "cash_observed_at": stamp,
                    "cash_cad": cad,
                    "cash_usd": usd,
                    "value_cad": holdings[symbol] + cad + usd * 1.4,
                    "positions": [
                        {
                            "symbol": symbol,
                            "currency": "USD" if usd else "CAD",
                            "quantity": units,
                            "price": price,
                            "previous": previous,
                            "last_trade_day": stamp[:10],
                            "market_value": market,
                        }
                    ],
                }
            total = sum(holdings.values()) + cash + 280
            targets = {"ACME": 30, "BOND": 47, "NTH": 18, "DEMO:40004040": 5}
            allocation = build_allocation_snapshot_from_values(
                holdings, cash, 200, total, targets, 1.4
            )
            _import_valuation(
                db,
                {
                    "date": stamp[:10],
                    "as_of": stamp,
                    "total_cad": total,
                    "usd_to_cad": 1.4,
                    "accounts": accounts,
                    "rules": {"resolved_targets": targets},
                    "accuracy": allocation.accuracy,
                    "transfers": [],
                    "external": {
                        "DEMO:40004040": {
                            "balance_cad": 16200,
                            "last_transaction_date": "2026-12-31",
                        }
                    },
                },
                ids,
            )
        for number, amount, day in [
            ("10001010", 2000, 5),
            ("20002020", 0, 0),
            ("30003030", -500, 12),
        ]:
            changes = {}
            if amount:
                when = f"2027-01-{day:02}T12:00:00-05:00"
                changes[when[:10]] = [
                    {
                        "transactionDate": when,
                        "tradeDate": when,
                        "settlementDate": when,
                        "action": "DEP" if amount > 0 else "EFT",
                        "type": "Deposits" if amount > 0 else "Withdrawals",
                        "currency": "CAD",
                        "symbol": "",
                        "symbolId": 0,
                        "description": "Demo cash flow",
                        "netAmount": amount,
                        "grossAmount": amount,
                        "quantity": 0,
                        "price": 0,
                        "commission": 0,
                    }
                ]
            _import_read(
                db,
                {
                    "account": number,
                    "as_of": stamp,
                    "start": "2027-01-01T00:00:00-05:00",
                    "end": stamp,
                    "status": "ok",
                    "changes": changes,
                    "disputed": {},
                },
                ids,
            )
