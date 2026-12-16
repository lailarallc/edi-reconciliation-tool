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



def test_urgent_needs_a_window_that_has_not_closed_yet():
    # The whole fragment, so a changed bound (+ 6, < instead of between,
    # a dropped lower bound) fails here. No Postgres in unit tests.
    sql = " ".join(DISPUTE_URGENT_SQL.split())
    assert sql == ("coalesce(dispute_window_expires_at between current_date"
                   " and current_date + 7, false)")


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
    seen: list[str] = []

    def q(sql, params=()):
        seen.append(" ".join(sql.split()))
        return []
    monkeypatch.setattr(db, "is_configured", lambda: True)
    monkeypatch.setattr(db, "query", q)
    client.get("/api/catalog/drilldown", params={"class": "short_pay"})
    sql = seen[-1]
    assert "filter (where dispute_window_expires_at >= current_date) over () as open_count" in sql
    assert "filter (where dispute_window_expires_at < current_date) over () as expired_count" in sql
