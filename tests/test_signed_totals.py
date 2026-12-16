"""Signed dollars never net, and drill-down summaries cover every row (no DB).

shipped_not_invoiced is signed (positive under-billed, negative
over-invoiced). The hero cards sum magnitudes; the lifecycle callouts,
the catalog drill-down total and the row order summed or sorted the
signed value, and the catalog summary counted only the rows on the page.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import dashboard.db as db


@pytest.fixture
def client():
    from dashboard.app import app
    with TestClient(app) as c:
        yield c


@pytest.fixture
def seen(monkeypatch):
    calls: list[str] = []

    def q(sql, params=()):
        calls.append(" ".join(sql.split()))
        return []
    monkeypatch.setattr(db, "is_configured", lambda: True)
    monkeypatch.setattr(db, "query", q)
    return calls


def test_lifecycle_callouts_sum_magnitudes(seen):
    from dashboard.routes.lifecycle import get_callout_stats
    get_callout_stats()
    assert "sum(abs(dollar_impact))" in seen[-1]


@pytest.mark.parametrize("url,params", [
    ("/exceptions", {}),
    ("/api/catalog/drilldown", {"class": "shipped_not_invoiced"}),
    ("/api/lifecycle/drilldown", {"callout": "1"}),
])
def test_row_lists_rank_by_size_so_over_invoiced_rows_are_not_pushed_last(client, seen, url, params):
    client.get(url, params=params)
    row_sql = [s for s in seen if "order by" in s and "fct_exceptions" in s]
    assert row_sql, url
    assert all("order by abs(dollar_impact) desc" in s for s in row_sql), url


def test_catalog_summary_counts_every_matching_row_not_the_page(client, monkeypatch):
    def q(sql, params=()):
        if "dollar_impact," not in sql:
            return []
        return [{
            "partner_id": "KEHE", "exception_class": "shipped_not_invoiced",
            "po_number": "DPO-KEHE-000001", "sku": "CHP-PS-009",
            "invoice_number": "KEHE-INV-000001", "dollar_impact": d,
            "dispute_window_days": 60, "dispute_window_expires_at": "2026-03-01",
            "dispute_urgent": False, "total_count": 9173,
            "total_abs_dollars": 3_408_237.0, "open_count": 0, "expired_count": 9173,
        } for d in (-5.0, 4.0)]
    monkeypatch.setattr(db, "is_configured", lambda: True)
    monkeypatch.setattr(db, "query", q)
    body = client.get("/api/catalog/drilldown",
                      params={"class": "shipped_not_invoiced", "limit": 2}).json()
    assert body["summary"] == {"total": 9173, "shown": 2, "total_dollars_fmt": "$3.4M",
                               "still_open": 0, "expired": 9173}
    assert all("total_count" not in r and "open_count" not in r for r in body["rows"])


def test_catalog_summary_bar_says_when_only_the_top_rows_are_shown():
    src = (Path(__file__).resolve().parents[1] / "dashboard" / "templates"
           / "catalog.html").read_text(encoding="utf-8")
    assert "summary.shown < summary.total" in src


def test_catalog_summary_sums_magnitudes_over_every_row_before_the_limit(client, seen):
    client.get("/api/catalog/drilldown", params={"class": "shipped_not_invoiced"})
    sql = seen[-1]
    assert "coalesce(sum(abs(dollar_impact)) over (), 0) as total_abs_dollars" in sql
    assert "count(*) over () as total_count" in sql
    # Window aggregates run before LIMIT, so they cover every matching row.
    assert sql.index("over ()") < sql.index("limit %s")
