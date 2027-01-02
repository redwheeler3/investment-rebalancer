"""Capture posted Questrade activity during the transition to the dashboard.

The scheduled writer owns an encrypted JSON Lines journal. Replaying it gives
the last accepted rows for each account and Toronto day, plus which intervals
were actually read. Empty responses cover time too. Nothing here classifies a
cash flow, updates a transfer or advances the planner.
"""

import json
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, DecimalException
from pathlib import Path

import requests

from src.broker_cash import BROKER_ZONE
from src.encrypted_state import read_encrypted_text, write_encrypted_text
from src.history import household_date
from src.portfolio import get_account_total_value_cad
from src.questrade_client import QuestradeRefreshError

DAY = timedelta(days=1)
WINDOW = 30


class ActivityGap(RuntimeError):
    """One or more intervals remain unresolved after saving successful reads."""


def broker_timestamp(value):
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError("Broker timestamp has no offset.")
    return result


def normalize_activity(row):
    """Keep broker business fields only. Numeric spelling cannot identify a fill."""
    if not isinstance(row, dict) or row.get("currency") not in ("CAD", "USD"):
        raise ValueError("Invalid broker activity.")
    item = {}
    for key in ("type", "action", "symbol", "description"):
        value = row[key]
        if not isinstance(value, str) or (key == "type" and not value.strip()):
            raise ValueError("Invalid activity text.")
        item[key] = value
    item["currency"] = row["currency"]
    for key in ("transactionDate", "tradeDate", "settlementDate"):
        stamp = broker_timestamp(row[key])
        item[key] = stamp.astimezone(UTC).isoformat()
    symbol_id = row["symbolId"]
    if type(symbol_id) is not int or not 0 <= symbol_id < 2**64:
        raise ValueError("Invalid broker symbol ID.")
    item["symbolId"] = symbol_id
    for key in (
        "quantity",
        "price",
        "grossAmount",
        "commission",
        "netAmount",
    ):
        amount = Decimal(str(row[key]))
        if not amount.is_finite():
            raise ValueError("Invalid activity amount.")
        item[key] = str(amount.normalize()) if amount else "0"
    return item


def _days(start, end):
    while start <= end:
        yield start
        start += DAY


def closed_days(start: datetime, end: datetime):
    """A read through part of today's Toronto session cannot close that day."""
    last = end.date() if end.time() == time.max else end.date() - DAY
    return _days(start.date(), last)


def _windows(since, now, complete):
    """Repair missing closed days oldest first, then overlap the last 30 days."""
    recent = now.date() - (WINDOW - 1) * DAY
    cursor = since
    while cursor < recent:
        if cursor in complete:
            cursor += DAY
            continue
        first = cursor
        while (
            cursor < recent
            and cursor not in complete
            and (cursor - first).days < WINDOW
        ):
            cursor += DAY
        yield (
            datetime.combine(first, time.min, BROKER_ZONE),
            datetime.combine(cursor - DAY, time.max, BROKER_ZONE),
        )
    yield datetime.combine(recent, time.min, BROKER_ZONE), now


def _counts(rows):
    return Counter(json.dumps(row, sort_keys=True) for row in rows)


def verify_valuation(event):
    """Check a captured valuation before either encrypted or SQLite storage."""
    stamp = broker_timestamp(event["as_of"])
    if event["date"] != household_date(stamp).isoformat():
        raise ValueError("Incorrect valuation reporting day.")
    total = sum(Decimal(str(a["value_cad"])) for a in event["accounts"].values())
    total += sum(Decimal(str(b["balance_cad"])) for b in event["external"].values())
    total += sum(
        Decimal(str(t["in_transit_cad"])) - Decimal(str(t["source_offset_cad"]))
        for t in event["transfers"]
    )
    if abs(total - Decimal(str(event["total_cad"]))) > Decimal("0.005"):
        raise ValueError("Account valuations do not reconcile to household value.")


class ActivityHistory:
    """Materialize the accepted activity for replay without discarding revisions."""

    def __init__(self, path: Path):
        self.path = path
        self.days = defaultdict(dict)
        self.complete = defaultdict(set)
        self.first = {}
        self.through = {}
        self.conflicts = set()
        self._content = ""
        self._pending = []
        if path.exists():
            self._content = read_encrypted_text(path)
            if not self._content.endswith("\n"):
                raise ValueError("Incomplete history journal.")
            for event in self.events():
                self._apply(event)

    def events(self):
        """Replay durable observations in source order, including failed reads."""
        for line in self._content.splitlines():
            yield json.loads(line)

    def first_uncovered(self, account):
        """First Toronto day lacking a complete, undisputed observation."""
        day = self.first[account]
        while day in self.complete[account]:
            day += DAY
        return day

    def _apply(self, event):
        if event["kind"] == "valuation":
            return
        if event["kind"] != "activity":
            raise ValueError("Unknown history record.")
        account = event["account"]
        start, end = broker_timestamp(event["start"]), broker_timestamp(event["end"])
        self.first[account] = min(start.date(), self.first.get(account, start.date()))
        if event["status"] != "ok":
            return
        self.through[account] = max(end, self.through.get(account, end))
        self.complete[account].update(closed_days(start, end))
        for key, rows in event["changes"].items():
            day = date.fromisoformat(key)
            self.days[account][day] = rows
            self.conflicts.discard((account, day))
        for key in event["disputed"]:
            day = date.fromisoformat(key)
            self.conflicts.add((account, day))
            self.complete[account].discard(day)

    def _append(self, event):
        if event["kind"] == "valuation":
            verify_valuation(event)
        line = json.dumps(event, separators=(",", ":"), allow_nan=False)
        self._apply(event)
        self._pending.append(line)

    def _save(self):
        """Commit observations and coverage together. Keep plaintext in memory."""
        if self._pending:
            content = self._content + "".join(line + "\n" for line in self._pending)
            write_encrypted_text(self.path, content)
            self._content = content
            self._pending.clear()

    def _compare(self, number, rows, start, end):
        observed = defaultdict(list)
        for raw in rows:
            item = normalize_activity(raw)
            posted = broker_timestamp(item["transactionDate"])
            if not start <= posted <= end:
                # The broker can select trades by execution date even when the
                # posting belongs to a different window.
                if (
                    item["type"] == "Trades"
                    and start <= broker_timestamp(item["tradeDate"]) <= end
                ):
                    continue
                raise ValueError("Posting outside the requested interval.")
            observed[posted.astimezone(BROKER_ZONE).date()].append(item)

        changes, disputed = {}, {}
        for day in _days(start.date(), end.date()):
            old = self.days[number].get(day, [])
            new = observed[day]
            # A second identical row may be a second fill. Compare multisets,
            # retaining the response order inside each accepted revision.
            before, after = _counts(old), _counts(new)
            if before - after:
                disputed[day.isoformat()] = new
            elif before != after or (number, day) in self.conflicts:
                changes[day.isoformat()] = new
        return changes, disputed

    def _read(self, client, number, start, end, now):
        event = {
            "kind": "activity",
            "account": number,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "as_of": now.isoformat(),
        }
        try:
            rows = client.get_activities(number, event["start"], event["end"])
            changes, disputed = self._compare(number, rows, start, end)
            if disputed:
                earlier = {
                    broker_timestamp(item["tradeDate"]).astimezone(BROKER_ZONE).date()
                    for day in disputed
                    for item in self.days[number][date.fromisoformat(day)]
                    if item["type"] == "Trades"
                    and broker_timestamp(item["tradeDate"]) < start
                }
                # Check only the affected execution dates. The extra reads do
                # not establish coverage outside the requested posting window.
                for day in sorted(earlier):
                    extra = client.get_activities(
                        number,
                        datetime.combine(day, time.min, BROKER_ZONE).isoformat(),
                        datetime.combine(day, time.max, BROKER_ZONE).isoformat(),
                    )
                    found = [
                        normalize_activity(item)
                        for item in extra
                        if item["type"] == "Trades"
                        and broker_timestamp(item["tradeDate"])
                        .astimezone(BROKER_ZONE)
                        .date()
                        == day
                        and start <= broker_timestamp(item["transactionDate"]) <= end
                    ]
                    # Overlapping responses can both contain the same fills.
                    present = _counts(normalize_activity(item) for item in rows)
                    for item in found:
                        key = json.dumps(item, sort_keys=True)
                        if present[key]:
                            present[key] -= 1
                        else:
                            rows.append(item)
                if earlier:
                    changes, disputed = self._compare(number, rows, start, end)
        except QuestradeRefreshError:
            raise
        except requests.RequestException as error:
            code = getattr(error.response, "status_code", None)
            event["status"] = f"http_{code}" if code else "unavailable"
        except (KeyError, TypeError, ValueError, DecimalException, OverflowError):
            event["status"] = "invalid"
        else:
            event.update(status="ok", changes=changes, disputed=disputed)
        self._append(event)
        return event["status"] == "ok"

    def collect(self, clients, since: date, now: datetime):
        """Read all accounts even if one fails. Credential errors stop the run."""
        if now.utcoffset() is None:
            raise ValueError("Collection requires an offset-aware cutoff.")
        now = now.astimezone(BROKER_ZONE)
        if since > now.date():
            raise ValueError("Collection start is in the future.")
        sources = defaultdict(list)
        discovery_failures = 0
        for client in clients:
            try:
                for account in client.get_accounts():
                    number = account["number"]
                    if not isinstance(number, str) or not number.strip():
                        raise ValueError("Invalid account identifier.")
                    sources[number].append(client)
            except QuestradeRefreshError:
                raise
            except (requests.RequestException, KeyError, TypeError, ValueError):
                discovery_failures += 1

        failures = 0
        try:
            for number in sorted(set(sources) | set(self.first)):
                matches = sources[number]
                if len(matches) != 1:
                    discovery_failures += 1
                    continue
                client = matches[0]
                first = since
                # A later command-line date cannot silently waive a prior gap.
                if number in self.first and since >= self.first[number]:
                    first = self.first_uncovered(number)
                for start, end in _windows(first, now, self.complete[number]):
                    if not self._read(client, number, start, end, now):
                        failures += 1
        finally:
            self._save()
        if discovery_failures or not sources:
            raise ValueError(
                f"Broker discovery incomplete: {discovery_failures} failed account checks."
            )
        if failures or self.conflicts:
            oldest = min(self.first_uncovered(number) for number in sources)
            raise ActivityGap(
                f"Activity history incomplete from {oldest}: {failures} failed reads, "
                f"{len(self.conflicts)} disputed account days."
            )
        return len(sources)

    def record_valuation(self, portfolio, fx, rules, now, *, accuracy=None):
        """Record the reconciled snapshot without inventing cash-flow timestamps."""
        if {a.number for a in portfolio.accounts} != set(self.first):
            raise ValueError("Account membership changed during collection.")

        def position(p):
            quote = portfolio.holdings.get(p.symbol)
            return {
                "symbol": p.symbol,
                "symbol_id": p.symbol_id,
                "currency": p.currency,
                "quantity": p.quantity,
                "market_value": p.market_value,
                "price": quote.current_price if quote else p.current_price,
                "previous": (quote.prev_close_price or None) if quote else None,
                "last_trade_day": quote.last_trade_day if quote else None,
            }

        accounts = {}
        for account in portfolio.accounts:
            accounts[account.number] = {
                "type": account.account_type,
                "registration": account.client_account_type,
                "cash_cad": account.cash_cad,
                "cash_usd": account.cash_usd,
                "cash_observed_at": account.cash_observed_at.isoformat(),
                "value_cad": get_account_total_value_cad(account, fx),
                "positions": [position(p) for p in account.positions],
            }
        external = {key: asdict(b) for key, b in portfolio.external_balances.items()}
        transfers = [asdict(t) for t in portfolio.transfer_progress]
        self._append(
            {
                "kind": "valuation",
                "as_of": now.isoformat(),
                "date": household_date(now).isoformat(),
                "usd_to_cad": fx,
                "total_cad": portfolio.total_value_cad,
                "accounts": accounts,
                "external": external,
                "transfers": transfers,
                "rules": rules,
                "accuracy": accuracy,
            }
        )
        self._save()
