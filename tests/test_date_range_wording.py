"""Date ranges read "Jan 2023 to Feb 2026", not with a hyphen (fleet ruling, 2026-12-12)."""
from __future__ import annotations

import html
import re
from datetime import date

import pytest
from fastapi.testclient import TestClient

import dashboard.db as db

_HYPHEN_RANGE = re.compile(r"\b(19|20)\d{2} - [A-Z][a-z]{2}\b")


@pytest.fixture
def client():
    from dashboard.app import app
    with TestClient(app) as c:
        yield c


def _bounds_only(sql, params=()):
    if "min(dispute_date_anchor)" in sql:
        return [{"min_date": date(2023, 1, 2), "max_date": date(2026, 2, 6)}]
    return []


@pytest.fixture
def fake_db(monkeypatch):
    monkeypatch.setattr(db, "is_configured", lambda: True)
    monkeypatch.setattr(db, "query", _bounds_only)


def _text(resp):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", resp.text)).split())


def test_catalog_states_the_corpus_window_with_to(client):
    text = _text(client.get("/catalog"))
    assert "Jan 2023 to Feb 2026" in text
    assert not _HYPHEN_RANGE.search(text)


def test_catalog_active_range_label_uses_to(client):
    text = _text(client.get("/catalog?date_start=2024-01-05&date_end=2024-03-09"))
    assert "Jan 05, 2024 to Mar 09, 2024" in text
    assert not _HYPHEN_RANGE.search(text)


@pytest.mark.parametrize("path", ["/catalog", "/"])
def test_full_corpus_label_uses_to(client, fake_db, path):
    text = _text(client.get(path))
    assert "Jan 02, 2023 to Feb 06, 2026 (full corpus)" in text
    assert not _HYPHEN_RANGE.search(text)


def test_corpus_date_range_uses_to(fake_db):
    from dashboard.routes.exceptions import get_corpus_date_range
    assert get_corpus_date_range() == "Jan 2023 to Feb 2026"


def test_dashboard_active_range_label_uses_to(client, fake_db):
    text = _text(client.get("/?date_start=2024-01-05&date_end=2024-03-09"))
    assert "Jan 05, 2024 to Mar 09, 2024" in text
    assert not _HYPHEN_RANGE.search(text)


@pytest.mark.parametrize("path", ["/catalog", "/"])
def test_date_picker_separator_reads_to(client, fake_db, path):
    page = client.get(path).text
    assert re.search(r'class="date-range-bar__sep">\s*to\s*<', page)
    assert not re.search(r'class="date-range-bar__sep">\s*-\s*<', page)
