"""Local snapshot dashboard. Run dev.ps1, or dev.ps1 -Demo with sample data."""

import argparse
import csv
from io import StringIO
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from src.dashboard.database import open_database
from src.dashboard.demo_marks import seed_marks
from src.dashboard.local_login import LocalLogin
from src.dashboard.reports import TYPE_LABELS, Reports, seed_demo
from src.dashboard.snapshot import read_snapshot

ROOT = Path(__file__).parent
templates = Jinja2Templates(directory=ROOT / "templates")


def money(value, currency="CAD", *, price=False):
    symbol = "US$" if currency == "USD" else "$"
    digits = max(2, -value.normalize().as_tuple().exponent) if price else 2
    return ("−" if value < 0 else "") + symbol + f"{abs(value):,.{digits}f}"


def percent(rate, precision=2):
    return "—" if rate is None else f"{rate:+.{precision}%}".replace("-", "−")


def compact(value):
    return format(value.normalize(), ",f")


templates.env.filters.update(money=money, percent=percent, compact=compact)


def csv_report(page, context):
    out = StringIO()
    writer = csv.writer(out)
    if page == "overview":
        current = context.get("current")
        through = current.day if current else f"{context['through']}-12-31"
        writer.writerow(
            [
                "Through",
                "Account",
                "Number",
                "Value CAD",
                "Cash CAD",
                "Cash USD",
                "Positions",
                "Last savings transaction",
            ]
        )
        for item in context["accounts"]:
            balance = current.balances[item.key] if current else None
            writer.writerow(
                [
                    through,
                    csv_label(item.name),
                    csv_label(item.number),
                    balance.value if balance else item.value,
                    balance.cad if balance and not balance.statement else "",
                    balance.usd if balance and not balance.statement else "",
                    csv_label(", ".join(balance.symbols)) if balance else "",
                    balance.statement if balance else "",
                ]
            )
        if current:
            for label, amount in current.adjustments:
                writer.writerow([through, label, "", amount, "", "", "", ""])
    elif page == "performance":
        name = context["selected"].name if context["selected"] else "Household"
        writer.writerow(
            [
                "Account",
                "Year",
                "Opening CAD",
                "Net contributions CAD",
                "Gain CAD",
                "Closing CAD",
                context["method"].upper() + " %",
                *(name + " %" for name in context["references"]),
                "Coverage",
            ]
        )
        for year, r in context["annual"].items():
            writer.writerow(
                [
                    csv_label(name),
                    year,
                    r.opening,
                    r.contributions,
                    r.gain,
                    r.closing,
                    *(
                        "" if rate is None else f"{100 * rate:.6f}"
                        for rate in context["series"][year]
                    ),
                    "Insufficient valuation evidence" if r.rate is None else "",
                ]
            )
    elif context["kind"] == "flows":
        writer.writerow(["Date", "Account", "Amount CAD"])
        for row in context["rows"]:
            writer.writerow([row["day"], csv_label(row["account"].name), row["net"]])
    else:
        writer.writerow(
            [
                "Transaction date",
                "Account",
                "Number",
                "Account type",
                "Settlement date",
                "Activity type",
                "Action",
                "Symbol",
                "Description",
                "Units",
                "Currency",
                "Price",
                "Gross",
                "Commission",
                "Net",
                "Amount CAD",
                "Source",
                "Source row",
            ]
        )
        for row in context["rows"]:
            item = row["account"]
            writer.writerow(
                [
                    row["day"],
                    csv_label(item.name),
                    csv_label(item.number),
                    csv_label(row.get("account_type", "")),
                    row.get("settlement_day", ""),
                    csv_label(row["activity_type"]),
                    csv_label(row.get("action", "")),
                    csv_label(row.get("symbol", "")),
                    csv_label(row.get("description", "")),
                    row.get("quantity", ""),
                    row["currency"],
                    row.get("price", ""),
                    row.get("gross", ""),
                    row.get("commission", ""),
                    row["net"],
                    row["net"] if row["currency"] == "CAD" else "",
                    row["source"],
                    row["source_row"],
                ]
            )
    return Response(
        out.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{page}.csv"'},
    )


def csv_label(label: str) -> str:
    return "'" + label if label.lstrip().startswith(("=", "+", "-", "@")) else label


def create_app(*, demo: bool = False) -> FastAPI:
    """The startup choice determines both the data source and the login policy."""
    login = None if demo else LocalLogin.from_settings()
    engine = open_database() if demo else read_snapshot()
    try:
        if demo:
            marks, benchmarks = seed_demo(engine)
            seed_marks(engine)
        reports = Reports.load(engine)
        if demo:
            reports.marks, reports.benchmarks = marks, benchmarks
    finally:
        engine.dispose()
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    if login:
        login.install(app)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
    app.mount("/assets", StaticFiles(directory=ROOT / "static"), name="assets")

    @app.middleware("http")
    async def private_response(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'self' https://accounts.google.com"
        )
        return response

    @app.get("/")
    async def home(request: Request):
        if login and not login.current(request):
            return templates.TemplateResponse(
                request,
                "signin.html",
                {"failed": bool(request.query_params.get("signin"))},
            )
        return RedirectResponse("/overview", 303)

    @app.get("/{page}")
    async def report(
        request: Request,
        page: Literal["overview", "performance", "transactions", "settings"],
        account: int = 0,
        year: int | None = None,
        method: Literal["xirr", "twr"] = "xirr",
        kind: Literal["all", "flows", "trades"] = "all",
        security: str = "",
        download: bool = False,
    ):
        user = login.current(request) if login else None
        if login and not user:
            if download:
                raise HTTPException(401)
            return RedirectResponse("/", 303)
        if account and account not in reports.accounts:
            raise HTTPException(404)
        period = year if year is not None else reports.through
        if page == "settings":
            if download:
                raise HTTPException(404)
            data = {
                "account": account,
                "year": period,
                "coverage": reports.coverage.values(),
            }
        elif page == "transactions":
            categories = request.query_params.getlist("category")
            if any(key not in TYPE_LABELS for key in categories):
                raise HTTPException(422)
            if security and not any(
                row["symbol"] == security for row in reports.activity
            ):
                raise HTTPException(404)
            data = reports.transactions(account, period, kind, categories, security)
            if period and period not in data["years"]:
                if download:
                    raise HTTPException(404)
                data = reports.transactions(
                    account, reports.through, kind, categories, security
                )
            data["export_query"] = urlencode(
                {
                    "account": account,
                    "year": data["year"],
                    "kind": data["kind"],
                    "category": data["categories"],
                    "security": security,
                    "download": "true",
                },
                doseq=True,
            )
        else:
            data = reports.context(account, period)
        if page == "performance":
            if period not in data["annual"]:
                data["year"] = reports.through
            reports.performance_view(data, method)
        elif page == "overview":
            reports.overview(data)
        if download:
            return csv_report(page, data)
        return templates.TemplateResponse(
            request, "report.html", {**data, "page": page, "user": user}
        )

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--demo", action="store_true", help="Start with synthetic history only."
    )
    args = parser.parse_args()
    uvicorn.run(
        create_app(demo=args.demo),
        host="127.0.0.1",
        port=8010,
        proxy_headers=False,
        access_log=False,
    )


if __name__ == "__main__":
    main()
