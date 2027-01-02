"""Money-weighted returns on dated CAD cash flows, independent of storage."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import pairwise
from math import exp, expm1, fsum, isfinite

Flow = tuple[date, Decimal]


def time_weighted_return(
    opening: Decimal,
    closing: Decimal,
    flows: Iterable[Flow],
    before_flows: dict[date, Decimal],
) -> float | None:
    """Link growth between verified pre-flow marks for one calendar year.

    A day with several entries needs a verified common boundary. A date alone
    is insufficient evidence that all entries occurred at the same valuation.
    """
    grouped = defaultdict(Decimal)
    for day, amount in flows:
        grouped[day] += amount
    factor = Decimal(1)
    base = opening
    for day, amount in sorted(grouped.items()):
        before = before_flows.get(day)
        if before is None or before < 0 or base < 0:
            return None
        if base > 0:
            factor *= before / base
        elif before != 0:
            return None
        base = before + amount
    if base <= 0 or closing < 0:
        return None
    return float(factor * closing / base - 1)


def _roots(terms: list[tuple[float, float]]) -> list[float]:
    """Find distinct log growth factors, including roots between same-sign endpoints.

    Each term is amount * exp(time * x), with time increasing from 0 to 1.
    For a single sign change the root is unique. Otherwise divide by the
    exponential at a sign change and differentiate. This removes at least
    one sign change, and the derivative's roots split the original curve
    into monotone intervals. Dividing by a positive factor preserves zeros.
    """
    changes = [t for (_, a), (t, b) in pairwise(terms) if (a > 0) != (b > 0)]
    if not changes:
        return []
    turns = []
    if len(changes) > 1:
        pivot = changes[0]
        turns = _roots([(t, a * (t - pivot)) for t, a in terms if t != pivot])

    def value(x):
        parts = [a * exp(t * x) for t, a in terms]
        # A turning point can itself be a zero. Allow only numerical noise.
        total = fsum(parts)
        return 0 if abs(total) <= 1e-14 * fsum(map(abs, parts)) else total

    # Beyond this range the loss is indistinguishable from 100% or the
    # implied growth exceeds 10^15 times the opening portfolio.
    points = [-36.0, *turns, 36.0]
    roots = []
    for lo, hi in pairwise(points):
        left, right = value(lo), value(hi)
        if left == 0:
            roots.append(lo)
        elif right != 0 and (left > 0) != (right > 0):
            for _ in range(60):
                mid = (lo + hi) / 2
                v = value(mid)
                if v == 0:
                    lo = hi = mid
                    break
                if (v > 0) == (left > 0):
                    lo = mid
                else:
                    hi = mid
            roots.append((lo + hi) / 2)
    if value(points[-1]) == 0:
        roots.append(points[-1])
    return roots


def money_weighted_return(flows: Iterable[Flow], *, annualized: bool) -> float | None:
    """Return a fraction, or None for insufficient, unsolved or ambiguous evidence.

    Use positive deposits and a negative terminal valuation. Solve over the
    invested span first so a short period does not require a huge annual rate.
    """
    daily = defaultdict(Decimal)
    for day, amount in flows:
        if not amount.is_finite():
            raise ValueError("Non-finite cash flow.")
        daily[day] += amount
    dates = sorted(d for d, v in daily.items() if v)
    if len(dates) < 2:
        return None
    first, last = dates[0], dates[-1]
    days = (last - first).days
    # Keep money in decimal through aggregation. Only the numerical solver
    # uses floating point, with the exponent measured back from the close.
    terms = [((last - day).days / days, float(daily[day])) for day in reversed(dates)]
    roots = _roots(terms)
    if len(roots) != 1:
        return None
    try:
        rate = expm1(roots[0] * (365 / days if annualized else 1))
    except OverflowError:
        return None
    return rate if isfinite(rate) and rate > -1 else None


@dataclass(frozen=True)
class Performance:
    opening: Decimal
    closing: Decimal
    contributions: Decimal
    gain: Decimal
    rate: float | None


def performance(
    start: date,
    end: date,
    opening: Decimal,
    closing: Decimal,
    flows: Iterable[Flow],
    *,
    annualized: bool = False,
) -> Performance:
    """Calculate one account or a household from the combined signed flows."""
    if start > end:
        raise ValueError("The reporting period ends before it starts.")
    entries = [(day, amount) for day, amount in flows if start <= day <= end]
    net = sum((amount for _, amount in entries), Decimal(0))
    rate = money_weighted_return(
        [(start, opening), *entries, (end, -closing)], annualized=annualized
    )
    return Performance(opening, closing, net, closing - opening - net, rate)
