"""Local closed-year dashboard. Run dev.ps1, or dev.ps1 -Demo with sample data."""

import argparse
import csv
from io import StringIO
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from src.dashboard.database import open_database
from src.dashboard.local_login import LocalLogin
from src.dashboard.reports import Reports, seed_demo
from src.dashboard.snapshot import read_snapshot

ROOT = Path(__file__).parent
templates = Jinja2Templates(directory=ROOT / "templates")


def money(value):
    return ("−" if value < 0 else "") + f"${abs(value):,.2f}"


def percent(rate, precision=2):
    return "—" if rate is None else f"{rate:+.{precision}%}".replace("-", "−")


templates.env.filters.update(money=money, percent=percent)


def csv_report(page, context):
    out = StringIO()
    writer = csv.writer(out)
    if page == "overview":
        writer.writerow(["Through", "Account", "Number", "Value CAD"])
        for item in context["accounts"]:
            writer.writerow(
                [
                    f"{context['through']}-12-31",
                    csv_label(item.name),
                    csv_label(item.number),
                    item.value,
                ]
            )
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
    else:
        writer.writerow(["Date", "Account", "Amount CAD"])
        for day, item, amount in context["flows"]:
            writer.writerow([day, csv_label(item.name), amount])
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
        page: Literal["overview", "performance", "transactions"],
        account: int = 0,
        year: int | None = None,
        method: Literal["xirr", "twr"] = "xirr",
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
        data = reports.context(account, period)
        if page == "performance" and period not in data["annual"]:
            data["year"] = reports.through
        if page == "transactions" and period and period not in data["years"]:
            if download:
                raise HTTPException(404)
            data = reports.context(account, reports.through)
        if page == "performance":
            reports.performance_view(data, method)
        elif page == "overview" and not account:
            data["policies"] = reports.policies()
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
