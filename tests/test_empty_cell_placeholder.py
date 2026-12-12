"""Empty table cells read "n/a", not a dash (owner ruling, 2026-12-12)."""
from __future__ import annotations

import pathlib
import re

import pytest
from fastapi.testclient import TestClient

import dashboard.db as db
from dashboard.routes.exceptions import _fmt_dollar

_ROOT = pathlib.Path(__file__).resolve().parents[1] / "dashboard"
# Every file that renders an empty-cell placeholder, server- or client-side.
_PLACEHOLDER_FILES = (
    "templates/_exception_rows.html",
    "templates/_ack_rows.html",
    "templates/catalog.html",
    "static/js/lifecycle.js",
)


def _empty_row(sql, params=()):
    if "dollar_impact," in sql:
        return [{
            "partner_id": "KEHE", "exception_class": "852_discrepancy",
            "po_number": None, "sku": None, "invoice_number": None,
            "dollar_impact": 10.0, "dispute_window_days": None,
            "dispute_window_expires_at": None, "dispute_urgent": False,
            "match_status": None, "total_count": 1,
        }]
    return []


@pytest.fixture
def client(monkeypatch):
    from dashboard.app import app
    monkeypatch.setattr(db, "is_configured", lambda: True)
    monkeypatch.setattr(db, "query", _empty_row)
    with TestClient(app) as c:
        yield c


def test_missing_dollar_amount_reads_n_a():
    assert _fmt_dollar(None) == "n/a"


def test_exception_row_with_no_po_sku_invoice_or_window_reads_n_a(client):
    page = client.get("/exceptions").text
    cells = re.findall(r'data-label="(PO number|SKU|Invoice)"[^>]*>\s*([^<]*?)\s*<', page)
    assert cells and all(v == "n/a" for _, v in cells), cells
    assert "—" not in page


@pytest.mark.parametrize("rel", _PLACEHOLDER_FILES)
def test_no_dash_placeholder_left_in_rendered_cells(rel):
    src = (_ROOT / rel).read_text(encoding="utf-8")
    code = [ln for ln in src.splitlines() if not ln.lstrip().startswith(("//", "*", "/*", "{#", "#"))]
    assert not [ln for ln in code if "—" in ln]
    assert "n/a" in src
