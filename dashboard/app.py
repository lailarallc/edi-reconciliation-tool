"""EDI Reconciliation Exception Dashboard.

FastAPI + Jinja2 + HTMX application.

Run:
    uvicorn dashboard.app:app --reload

Environment:
    DATABASE_URL   or individual POSTGRES_* vars (see dashboard/db.py)
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi import FastAPI, Request, Query
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import dashboard.db as db
from dashboard.labels import display_id, display_label, partner_from_key, partner_key
from dashboard.routes.exceptions import (
    get_exception_summary,
    get_exceptions,
    get_partners,
    get_997_status,
    get_997_rate,
    get_852_split,
    get_852_recall,
    get_corpus_date_range,
    get_date_range_bounds,
    PLANTING_RATE,
    _CLASS_LABELS,
    _fmt_dollar,
    DISPUTE_URGENT_SQL,
)
from dashboard.routes.lifecycle import (
    get_lifecycle_stats,
    get_lifecycle_partners,
    get_lifecycle_drilldown,
    get_callout_stats,
)
from dashboard.routes.catalog import get_patterns

_ROOT = Path(__file__).parent

app = FastAPI(title="EDI Reconciliation Dashboard", docs_url=None, redoc_url=None)
app.mount("/static",  StaticFiles(directory=str(_ROOT / "static")),         name="static")
# Starlette 1.0+ requires request as the first argument to TemplateResponse.
templates = Jinja2Templates(directory=str(_ROOT / "templates"))
# Partner IDs, and the PO/invoice numbers that embed them, render as public
# labels (lailara-website DECISIONS 2026-11-05).
templates.env.filters["partner_label"] = display_label
templates.env.filters["partner_key"] = partner_key
templates.env.filters["display_id"] = display_id

logger = logging.getLogger(__name__)
_RETRY_AFTER = {"Retry-After": "60"}


@app.exception_handler(db.DataUnavailable)
async def data_unavailable(request: Request, exc: db.DataUnavailable):
    """Serve an unreachable database as a 503, never as an empty result.

    An empty page reads as "the engine found no mismatches". A 503 tells the
    reader the figures are missing. The Fly health check uses /healthz, so
    the machine stays routable and visitors see this page, not a proxy error.
    """
    logger.error("data unavailable on %s: %s", request.url.path, exc)
    if request.url.path.startswith("/api/"):
        return JSONResponse({"error": "data temporarily unavailable"},
                            status_code=503, headers=_RETRY_AFTER)
    return templates.TemplateResponse(
        request, "unavailable.html", {"active_page": ""},
        status_code=503, headers=_RETRY_AFTER,
    )


@app.get("/healthz", response_class=PlainTextResponse)
async def healthz() -> str:
    """Liveness only; touches no database (see fly.toml [[http_service.checks]])."""
    return "ok"


# ---------------------------------------------------------------------------
# Main dashboard
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    partner: str = Query(default=""),
    exception_class: str = Query(default="", alias="class"),
    date_start: str = Query(default=""),
    date_end: str = Query(default=""),
):
    bounds     = get_date_range_bounds()
    summary, total_exposure = get_exception_summary(
        date_start=date_start, date_end=date_end,
    )
    exceptions = get_exceptions(
        partner=partner_from_key(partner), exception_class=exception_class,
        date_start=date_start, date_end=date_end,
    )
    partners   = get_partners()
    db_ok      = db.is_configured()

    active_start = date_start or (bounds["min_iso"] if bounds else "")
    active_end   = date_end or (bounds["max_iso"] if bounds else "")
    active_label = ""
    if bounds and not date_start and not date_end:
        active_label = f"{bounds['min_fmt']} to {bounds['max_fmt']} (full corpus)"
    elif active_start and active_end:
        from datetime import date as date_cls
        try:
            s = date_cls.fromisoformat(active_start)
            e = date_cls.fromisoformat(active_end)
            active_label = f"{s.strftime('%b %d, %Y')} to {e.strftime('%b %d, %Y')}"
        except ValueError:
            active_label = f"{active_start} to {active_end}"

    return templates.TemplateResponse(request, "dashboard.html", {
        "summary":          summary,
        "total_exposure":   total_exposure,
        "total_exposure_fmt": _fmt_dollar(total_exposure),
        "planting_rate_pct": f"{PLANTING_RATE:.0%}",
        "ack_rate":         get_997_rate(date_start=date_start, date_end=date_end),
        "split_852":        get_852_split(),
        "recall_852":       get_852_recall(),
        "exceptions":       exceptions,
        "partners":         partners,
        "selected_partner": partner,
        "selected_class":   exception_class,
        "class_labels":     _CLASS_LABELS,
        "db_ok":            db_ok,
        "date_bounds":      bounds,
        "date_start":       date_start,
        "date_end":         date_end,
        "active_start":     active_start,
        "active_end":       active_end,
        "active_label":     active_label,
        "active_page":      "dashboard",
    })


# ---------------------------------------------------------------------------
# HTMX partial — exception table rows only
# ---------------------------------------------------------------------------

@app.get("/exceptions", response_class=HTMLResponse)
async def exception_rows(
    request: Request,
    partner: str = Query(default=""),
    exception_class: str = Query(default="", alias="class"),
    date_start: str = Query(default=""),
    date_end: str = Query(default=""),
):
    exceptions = get_exceptions(
        partner=partner_from_key(partner), exception_class=exception_class,
        date_start=date_start, date_end=date_end,
    )
    return templates.TemplateResponse(request, "_exception_rows.html", {
        "exceptions": exceptions,
    })


# ---------------------------------------------------------------------------
# 997 ACK status section (HTMX partial)
# ---------------------------------------------------------------------------

@app.get("/ack-status", response_class=HTMLResponse)
async def ack_status(request: Request):
    acks = get_997_status()
    return templates.TemplateResponse(request, "_ack_rows.html", {
        "acks": acks,
    })


# ---------------------------------------------------------------------------
# Lifecycle visual page (U7)
# ---------------------------------------------------------------------------

@app.get("/lifecycle", response_class=HTMLResponse)
async def lifecycle_page(
    request: Request,
    partner: str = Query(default=""),
):
    code = partner_from_key(partner)
    stats = get_lifecycle_stats(partner=code)
    partners = get_lifecycle_partners()
    callouts = get_callout_stats(partner=code)
    # The chart footer names the partners; labels come from the shared map here,
    # so lifecycle.js carries no copy of them.
    partner_labels = [display_label(p, capitalize=False) for p in partners]
    lifecycle_json = json.dumps(
        {**stats, "callouts": callouts, "source": "live", "partner_labels": partner_labels,
         "planting_rate_pct": f"{PLANTING_RATE:.0%}"}
        if stats else {}
    )
    return templates.TemplateResponse(request, "lifecycle.html", {
        "active_page":       "lifecycle",
        "db_ok":             db.is_configured(),
        "lifecycle_json":    lifecycle_json,
        "partners":          partners,
        "selected_partner":  partner,
        "planting_rate_pct": f"{PLANTING_RATE:.0%}",
    })


# ---------------------------------------------------------------------------
# Failure pattern catalog (U8)
# ---------------------------------------------------------------------------

@app.get("/catalog", response_class=HTMLResponse)
async def catalog_page(
    request: Request,
    partner: str = Query(default=""),
    date_start: str = Query(default=""),
    date_end: str = Query(default=""),
):
    # The seven patterns are static; only the filter needs the database. An
    # outage hides the filter and says so instead of 503ing the whole page.
    order_data_unavailable = False
    try:
        partners = get_partners()
        bounds = get_date_range_bounds()
    except db.DataUnavailable:
        partners, bounds, order_data_unavailable = [], None, True

    active_label = ""
    if bounds and not date_start and not date_end:
        active_label = f"{bounds['min_fmt']} to {bounds['max_fmt']} (full corpus)"
    elif date_start or date_end:
        from datetime import date as date_cls
        try:
            s = date_cls.fromisoformat(date_start) if date_start else None
            e = date_cls.fromisoformat(date_end) if date_end else None
            parts = []
            if s:
                parts.append(s.strftime("%b %d, %Y"))
            if e:
                parts.append(e.strftime("%b %d, %Y"))
            active_label = " to ".join(parts)
        except ValueError:
            active_label = f"{date_start} to {date_end}"

    return templates.TemplateResponse(request, "catalog.html", {
        "active_page":      "catalog",
        "patterns":         get_patterns(),
        "partners":         partners,
        "selected_partner": partner,
        "date_bounds":      bounds,
        "date_start":       date_start,
        "date_end":         date_end,
        "active_label":     active_label,
        "order_data_unavailable": order_data_unavailable,
    })


# ---------------------------------------------------------------------------
# API: lifecycle numbers for the D3 visual (JSON endpoint)
# ---------------------------------------------------------------------------

@app.get("/api/catalog/drilldown")
async def api_catalog_drilldown(
    exception_class: str = Query(default="", alias="class"),
    partner: str = Query(default=""),
    date_start: str = Query(default=""),
    date_end: str = Query(default=""),
    limit: int = Query(default=100, ge=1, le=500),
) -> JSONResponse:
    """Return exception rows for a specific failure pattern class."""
    if not exception_class or not db.is_configured():
        return JSONResponse([])
    from dashboard.routes.exceptions import _date_where, row_class_label
    try:
        conditions = ["exception_class = %s"]
        params: list = [exception_class]
        code = partner_from_key(partner)
        if code:
            conditions.append("partner_id = %s")
            params.append(code)
        date_frag, date_params = _date_where(date_start, date_end)
        if date_frag:
            conditions.append(date_frag)
            params.extend(date_params)
        where = " and ".join(conditions)
        params.append(limit)
        rows = db.query(f"""
            select
                partner_id, exception_class, po_number, sku,
                invoice_number, dollar_impact,
                dispute_window_days, dispute_window_expires_at,
                {DISPUTE_URGENT_SQL} as dispute_urgent,
                -- Summary over every matching row, not only this page;
                -- magnitudes so signed rows cannot net.
                count(*) over () as total_count,
                coalesce(sum(abs(dollar_impact)) over (), 0) as total_abs_dollars,
                count(*) filter (where dispute_window_expires_at >= current_date)
                    over () as open_count,
                count(*) filter (where dispute_window_expires_at < current_date)
                    over () as expired_count
            from {db.MARTS_SCHEMA}.fct_exceptions
            where {where}
            order by abs(dollar_impact) desc nulls last
            limit %s
        """, tuple(params))
        first = rows[0] if rows else {}
        total = int(first.get("total_count", 0))
        total_dollars = float(first.get("total_abs_dollars", 0))
        still_open = int(first.get("open_count", 0))
        expired = int(first.get("expired_count", 0))
        for row in rows:
            for key in ("total_count", "total_abs_dollars", "open_count", "expired_count"):
                row.pop(key, None)
            amt = float(row["dollar_impact"] or 0)
            row["dollar_impact"] = amt   # numeric arrives as Decimal; JSON needs a float
            row["partner_label"] = display_label(row["partner_id"])
            row["po_display"] = display_id(row["po_number"], row["partner_id"])
            row["invoice_display"] = display_id(row["invoice_number"], row["partner_id"])
            row["dollar_fmt"] = _fmt_dollar(amt)
            row["class_label"] = row_class_label(row["exception_class"], row["dollar_impact"])
            if row["dispute_window_expires_at"]:
                row["dispute_window_expires_at"] = str(row["dispute_window_expires_at"])
            # Page data sits beside dollar figures: drop the raw partner code
            # and the IDs that embed it; the *_label/*_display fields stay.
            for raw in ("partner_id", "po_number", "invoice_number"):
                row.pop(raw, None)
        return JSONResponse({
            "rows": rows,
            "summary": {
                "total": total,
                "shown": len(rows),
                "total_dollars_fmt": _fmt_dollar(total_dollars),
                "still_open": still_open,
                "expired": expired,
            },
        })
    except Exception:
        logger.exception("catalog drilldown query failed")
        raise


@app.get("/api/lifecycle")
async def api_lifecycle(partner: str = Query(default="")) -> JSONResponse:
    code = partner_from_key(partner)
    stats = get_lifecycle_stats(partner=code)
    if stats:
        callouts = get_callout_stats(partner=code)
        return JSONResponse({**stats, "callouts": callouts, "source": "live",
                             "planting_rate_pct": f"{PLANTING_RATE:.0%}"})
    return JSONResponse({
        "ordered": 150, "shipped": 138, "invoiced": 150, "paid": 131,
        "callouts": [
            {"count": 12, "dollars": 1800.0},
            {"count": 12, "dollars": 2100.0},
            {"count": 19, "dollars": 2400.0},
        ],
        "source": "canonical",
    })


@app.get("/api/lifecycle/drilldown")
async def api_lifecycle_drilldown(
    callout: str = Query(default=""),
    partner: str = Query(default=""),
    offset: int = Query(default=0, ge=0),
) -> JSONResponse:
    result = get_lifecycle_drilldown(
        callout_index=callout, partner=partner_from_key(partner), offset=offset
    )
    return JSONResponse(result)
