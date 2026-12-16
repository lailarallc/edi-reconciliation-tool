"""Dispute urgency is judged on the day the page is read (no DB required).

fct_exceptions.dispute_urgent is fixed at mart build time and has no lower
bound, so it marks every expired window urgent. The live corpus ends in
2026, so every window has closed: the pages showed red "urgent" badges,
"Dispute expiring" on the cards and "N still disputable" in the catalog.
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

import dashboard.db as db
from dashboard.routes.exceptions import DISPUTE_URGENT_SQL


@pytest.fixture
def client():
    from dashboard.app import app
    with TestClient(app) as c:
        yield c


def _row(expires, dispute_open):
    return {
        "partner_id": "KEHE", "exception_class": "short_pay",
        "po_number": "DPO-KEHE-000001", "sku": "CHP-PS-009",
        "invoice_number": "KEHE-INV-000001", "dollar_impact": 10.0,
        "dispute_window_days": 30 if expires else None,
        "dispute_window_expires_at": expires, "dispute_urgent": False,
        "dispute_open": dispute_open, "match_status": "short_pay",
        "total_count": 3,
    }


def test_urgent_needs_a_window_that_has_not_closed_yet():
    sql = " ".join(DISPUTE_URGENT_SQL.split())
    assert "between current_date and current_date + 7" in sql
    assert "coalesce(" in sql, "a row with no window must read as not urgent, not null"


def test_no_query_reads_the_build_time_urgent_column(client, monkeypatch):
    seen: list[str] = []

    def q(sql, params=()):
        seen.append(sql)
        return []
    monkeypatch.setattr(db, "is_configured", lambda: True)
    monkeypatch.setattr(db, "query", q)
    client.get("/")
    client.get("/exceptions")
    client.get("/api/catalog/drilldown", params={"class": "short_pay"})
    client.get("/api/lifecycle/drilldown", params={"callout": "2"})
    urgent_sql = [s for s in seen if "dispute_urgent" in s]
    assert urgent_sql, "no query asked for urgency"
    for sql in urgent_sql:
        bare = re.sub(r"as\s+dispute_urgent", "", sql)
        assert "dispute_urgent" not in bare, f"query reads the mart column:\n{sql}"


def test_catalog_counts_expired_windows_as_expired_not_disputable(client, monkeypatch):
    def q(sql, params=()):
        if "fct_exceptions" in sql and "dollar_impact," in sql:
            return [_row("2026-03-01", False), _row("2027-01-10", True), _row(None, None)]
        return []
    monkeypatch.setattr(db, "is_configured", lambda: True)
    monkeypatch.setattr(db, "query", q)
    body = client.get("/api/catalog/drilldown", params={"class": "short_pay"}).json()
    assert body["summary"]["still_open"] == 1
    assert body["summary"]["expired"] == 1
    assert all("dispute_open" not in r for r in body["rows"])
