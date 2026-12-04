"""No real partner code in page data beside Cinderhaven dollars (no DB).

Item 5 (2026-12-04): filter option values, ?partner= query strings and the
drill-down JSON carry label keys and display IDs, never partner codes.
"""
from __future__ import annotations

import html
import json
import re

import pytest
from fastapi.testclient import TestClient

import dashboard.db as db

_REAL_CODES = re.compile(r"(?i)\b(kehe|unfi|walmartus|walmart|wmt)\b")
_EXPOSURE_CLASSES = ("ordered_not_asnd", "shipped_not_invoiced", "short_pay", "qty_mismatch")


@pytest.fixture
def client():
    from dashboard.app import app
    with TestClient(app) as c:
        yield c


def _summary_query(sql, params=()):
    """Answer the summary, partner and row queries; record partner params."""
    _summary_query.calls.append((sql, params))
    if "distinct partner_id" in sql:
        return [{"partner_id": p} for p in ("UNFI", "KEHE", "WALMARTUS")]
    if "group by exception_class" in sql:
        return [
            {"exception_class": c, "exception_count": 10 + i,
             "total_dollar_impact": 1_000_000.0 * (i + 1), "any_urgent": False}
            for i, c in enumerate(_EXPOSURE_CLASSES)
        ]
    if "dollar_impact," in sql:
        return [{
            "partner_id": "KEHE", "exception_class": "short_pay",
            "po_number": "DPO-KEHE-004127", "sku": "CHP-PS-009",
            "invoice_number": "KEHE-INV-004127", "dollar_impact": 1234.0,
            "dispute_window_days": 30, "dispute_window_expires_at": "2026-12-01",
            "dispute_urgent": False, "match_status": "short_pay", "total_count": 1,
        }]
    return []


_summary_query.calls = []


@pytest.fixture
def fake_db(monkeypatch):
    _summary_query.calls = []
    monkeypatch.setattr(db, "is_configured", lambda: True)
    monkeypatch.setattr(db, "query", _summary_query)
    return _summary_query


# --- item 5: no real partner code in page data --------------------------------

def test_partner_keys_round_trip_and_real_codes_are_not_accepted():
    from dashboard.labels import partner_from_key, partner_key
    assert partner_key("UNFI") == "distributor-a"
    assert partner_key("KEHE") == "distributor-b"
    assert partner_key("WALMARTUS") == "national-mass-retailer"
    for code in ("UNFI", "KEHE", "WALMARTUS"):
        assert partner_from_key(partner_key(code)) == code
        assert partner_from_key(code) == ""


@pytest.mark.parametrize("path", ["/", "/catalog", "/lifecycle"])
def test_pages_with_dollar_figures_carry_no_real_partner_code_anywhere(client, fake_db, monkeypatch, path):
    import dashboard.app as app_module
    monkeypatch.setattr(app_module, "get_lifecycle_partners", lambda: ["UNFI", "KEHE", "WALMARTUS"])
    monkeypatch.setattr(app_module, "get_lifecycle_stats", lambda partner="": {"ordered": 10, "shipped": 9, "invoiced": 9, "paid": 8})
    monkeypatch.setattr(app_module, "get_callout_stats", lambda partner="": [{"count": 1, "dollars": 500.0}])
    markup = client.get(path, params={"partner": "distributor-b"}).text
    leaked = sorted(set(m.group(0) for m in _REAL_CODES.finditer(markup)))
    assert not leaked, f"{path} page data carries real partner code(s) {leaked}"
    assert 'value="distributor-b"' in markup, "filter should offer label keys"


@pytest.mark.parametrize("url,params", [
    ("/api/catalog/drilldown", {"class": "short_pay", "partner": "distributor-b"}),
    ("/api/lifecycle/drilldown", {"callout": "0", "partner": "distributor-b"}),
])
def test_drilldown_json_carries_no_real_partner_code(client, fake_db, url, params):
    body = client.get(url, params=params).text
    assert "$" in json.loads(body)["rows"][0]["dollar_fmt"]
    assert not _REAL_CODES.search(body), f"{url} JSON carries a real partner code: {body}"


def test_label_key_filters_the_query_by_the_partner_code(client, fake_db):
    client.get("/exceptions", params={"partner": "distributor-b"})
    assert any("KEHE" in p for _, p in fake_db.calls), "label key did not reach the query as KEHE"
    fake_db.calls.clear()
    client.get("/exceptions", params={"partner": "KEHE"})
    assert not any("KEHE" in p for _, p in fake_db.calls), "a raw code should not filter"
