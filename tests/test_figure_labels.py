"""Headline and class totals say they are planted-error dollars (no DB).

Item 1 (2026-12-04): the headline and the four exposure class totals are
dollars attached to errors planted in a test corpus; the screen says so and
shows the planting rate beside them.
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


# --- item 1: planted-error dollars -------------------------------------------

def test_planting_rate_matches_the_corpus_generator_default():
    from dashboard.routes.exceptions import PLANTING_RATE
    src = open("corpus/generator/__main__.py", encoding="utf-8").read()
    m = re.search(r'"--injection-rate", type=float, default=([0-9.]+)', src)
    assert m, "generator --injection-rate default not found"
    assert PLANTING_RATE == float(m.group(1))


def test_headline_says_planted_errors_in_a_test_corpus_with_the_rate(client, fake_db):
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get("/").text)).split())
    assert "Total Exposure" not in text, "headline still reads as an exposure estimate"
    head = text[text.index("Dollars on planted errors"):][:400]
    assert "$10.0M" in head
    assert "Test corpus" in head and "30%" in head
    assert "Not an estimate of any brand's loss" in head


def test_each_of_the_four_class_totals_carries_the_planted_note_and_rate(client, fake_db):
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get("/").text)).split())
    for label, amount in (("Ordered, Not ASN'd", "$1.0M"), ("Shipped vs. Invoiced Gap", "$2.0M"),
                          ("Short Pay", "$3.0M"), ("Quantity Mismatch", "$4.0M")):
        i = text.index(f"{label} {amount}")
        card = text[i:i + 160]
        assert "dollars on errors planted at 30%, test corpus" in card, f"{label} card: {card}"


def test_shipped_vs_invoiced_card_says_dollars_count_under_the_first_flag(client, fake_db):
    # owner ruling 2026-12-09: the card shows $0 because a line's dollars
    # count once, on its first flag; the card says so.
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get("/").text)).split())
    note = "Its dollars are counted under each line's first flag."
    i = text.index("Shipped vs. Invoiced Gap $2.0M")
    assert note in text[i:i + 220]
    assert text.count(note) == 1, "note belongs on the shipped vs. invoiced card only"


# --- item 2: missing 997 as a rate with the count beside it -----------------

def test_missing_997_card_shows_rate_with_count(client, monkeypatch):
    def q(sql, params=()):
        if "int_997_match" in sql and "transmissions" in sql:
            return [{"unacked": 4_804, "transmissions": 32_000}]
        if "group by exception_class" in sql:
            return [{"exception_class": "missing_997_ack", "exception_count": 4_804,
                     "total_dollar_impact": 0.0, "any_urgent": False}]
        return []
    monkeypatch.setattr(db, "is_configured", lambda: True)
    monkeypatch.setattr(db, "query", q)
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get("/").text)).split())
    i = text.index("Missing 997 ACK")
    card = text[i:i + 200]
    assert "15.0%" in card, card
    assert "4,804 of 32,000" in card, card


# --- item 4: the methodology page says sub-tolerance errors pass silently ----

def test_methodology_says_one_each_over_is_flagged_at_0_cases(client):
    # rule set 2026-12-06: tolerance 0 cases
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get("/catalog").text)).split())
    i = text.index("UoM Mismatch uom_mismatch")
    assert "one each over on a 12-count case (1/12 of a case) is flagged" in text[i:i + 1500]
    assert "Errors smaller than the tolerance pass silently" not in text


def test_uom_card_no_longer_claims_the_invoice_leg_is_untested(client, monkeypatch):
    def q(sql, params=()):
        if "group by exception_class" in sql:
            return [{"exception_class": "ordered_not_asnd", "exception_count": 1,
                     "total_dollar_impact": 1.0, "any_urgent": False}]
        return []
    monkeypatch.setattr(db, "is_configured", lambda: True)
    monkeypatch.setattr(db, "query", q)
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get("/").text)).split())
    card = text[text.index("UoM Mismatch"):][:200]
    assert "not detectable at invoice level" not in card
    assert "none on the ASN or invoice" in card
    assert "smaller errors pass silently" not in card


def test_methodology_states_the_852_window_and_5_percent_threshold(client):
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get("/catalog").text)).split())
    card = text[text.index("852 Sell-Through Gap 852_discrepancy"):][:1200]
    assert "whole corpus" in card and "longer than the four-to-six-week ordering cycle" in card
    assert "exceeds 5% of its lifetime purchases" in card


# --- ruling 3: subtitle, lifecycle dollars, 852 card ---------------------------

def test_dashboard_subtitle_does_not_say_money_at_risk(client, fake_db):
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get("/").text)).split())
    assert "money is at risk" not in text
    assert "ranked by the dollars attached to each planted error" in text


def test_852_card_dollars_carry_the_planted_note(client, monkeypatch):
    def q(sql, params=()):
        if "group by exception_class" in sql:
            return [{"exception_class": "852_discrepancy", "exception_count": 7,
                     "total_dollar_impact": 1_800_000.0, "any_urgent": False}]
        return []
    monkeypatch.setattr(db, "is_configured", lambda: True)
    monkeypatch.setattr(db, "query", q)
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get("/").text)).split())
    card = text[text.index("852 Sell-Through Gap $1.8M"):][:160]
    assert "dollars on errors planted at 30%, test corpus" in card, card


def test_lifecycle_dollars_say_planted_errors_not_exposure(client, monkeypatch):
    import dashboard.app as app_module
    monkeypatch.setattr(app_module, "get_lifecycle_stats", lambda partner="": {"ordered": 10, "shipped": 9, "invoiced": 9, "paid": 8})
    monkeypatch.setattr(app_module, "get_callout_stats", lambda partner="": [{"count": 1, "dollars": 500.0}])
    monkeypatch.setattr(app_module, "get_lifecycle_partners", lambda: ["UNFI"])
    page = client.get("/lifecycle").text
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())
    assert "dollars leak" not in text
    assert "planted at a 30% rate in a test corpus" in text
    blob = re.search(r'<script id="lifecycle-data" type="application/json">(.*?)</script>', page, re.S).group(1)
    assert json.loads(blob)["planting_rate_pct"] == "30%"
    js = open("dashboard/static/js/lifecycle.js", encoding="utf-8").read()
    assert "exposure" not in js.lower(), "lifecycle.js still labels planted-error dollars as exposure"


def test_methodology_states_the_recall_matching_rule(client):
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get("/catalog").text)).split())
    rule = text[text.index("How recall is measured"):][:1500]
    for phrase in ("partner , order batch and PO", "partner and item",
                   "A row for a different partner, batch, PO or item does not count",
                   "No detection check is changed after the numbers are seen"):
        assert phrase in rule, phrase


# --- 2026-12-05 ruling: tolerance on screen; short pay as a second flag ------

def test_dashboard_states_the_zero_case_tolerance(client, fake_db):
    # rule set 2026-12-06: documents carry whole cases; tolerance 0 cases
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get("/").text)).split())
    assert "Quantity checks allow no gap: documents carry whole cases, so a line matches the order or is flagged." in text
    assert "one case per line" not in text


def test_methodology_states_short_pay_is_a_second_flag(client):
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get("/catalog").text)).split())
    assert "is a second flag, checked on every line that has an invoice and a payment" in text


def test_methodology_states_more_than_one_flag_per_line_and_dollars_once(client, fake_db):
    # rule set 2026-12-09: every check is its own flag; a line's dollars count once
    for page in ("/", "/catalog"):
        text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get(page).text)).split()).lower()
        assert "a line can carry more than one flag" in text, page
        assert "a later flag adds to its class's count and $0 to its dollars" in text, page
        assert "assigns exactly one status per PO line" not in text, page


def test_852_card_shows_explained_and_unexplained_parts(client, monkeypatch):
    def q(sql, params=()):
        if "from edi_marts.int_852_match" in sql:
            return [{"items": 100, "flagged": 0, "gap": 519567, "explained": 608328, "unexplained": -88761}]
        return _summary_query(sql, params)
    monkeypatch.setattr(db, "is_configured", lambda: True)
    monkeypatch.setattr(db, "query", q)
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get("/").text)).split())
    assert ("0 of 100 items over 5% unexplained. Sell-through minus ASN-shipped: +519,567 eaches = "
            "+608,328 explained (orders already reported without an ASN) -88,761 unexplained.") in text


def test_852_card_states_the_pipeline_limit_and_planted_cut_counts(client, fake_db, monkeypatch, tmp_path):
    import dashboard.routes.exceptions as ex
    f = tmp_path / "recall_852.json"
    f.write_text('{"items_cut": 31, "above_line": 24, "found": 23, "below_line": 7}', encoding="utf-8")
    monkeypatch.setattr(ex, "RECALL_852_PATH", f)
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get("/").text)).split())
    assert ("Limit: a gap under 5% cannot be told apart from stock still in the pipeline. "
            "Planted cuts: 24 items above 5%, 23 found; 7 below 5%, not expected to show.") in text


def test_852_recall_file_matches_the_validator_summary_keys():
    import json, pathlib
    p = pathlib.Path("dashboard/data/recall_852.json")
    if not p.exists():
        pytest.skip("written by corpus.validate --write-852-summary on the validated build")
    assert set(json.loads(p.read_text(encoding="utf-8"))) == {"items_cut", "above_line", "found", "below_line"}


@pytest.mark.parametrize("impact,label", [
    (-4.875, "Shipped vs. Invoiced Gap (over-invoiced)"),
    (190.0, "Shipped vs. Invoiced Gap (under-billed)"),
])
def test_gap_rows_name_their_direction(impact, label):
    from dashboard.routes.exceptions import row_class_label
    assert row_class_label("shipped_not_invoiced", impact) == label
    assert row_class_label("short_pay", impact) == "Short Pay"


def test_catalog_names_no_real_retailer(client):
    """Partner patterns and the example invoice sit beside dollar figures:
    the retailer appears only under its display label."""
    page = client.get("/catalog").text
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())
    assert "walmart" not in page.lower()
    assert "National mass retailer — High deduction volume" in text or "National mass retailer High deduction volume" in text
    assert "NMR-INV-055: $1,140.00" in text


def test_total_card_states_what_it_leaves_out_and_excludes_852(client, monkeypatch):
    """Live build: four classes sum to $4.3M; the 852 gap ($446,819) is left out
    by design, and the card must say so."""
    figures = {"ordered_not_asnd": 3408237.0, "shipped_not_invoiced": 76.0, "short_pay": 538256.0,
               "qty_mismatch": 335947.0, "852_discrepancy": 446819.0}
    def q(sql, params=()):
        if "group by exception_class" in sql:
            return [{"exception_class": c, "exception_count": 1, "total_dollar_impact": d, "any_urgent": False}
                    for c, d in figures.items()]
        return _summary_query(sql, params)
    monkeypatch.setattr(db, "is_configured", lambda: True)
    monkeypatch.setattr(db, "query", q)
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", client.get("/").text)).split())
    assert "Dollars on planted errors $4.3M" in text
    assert "Sums the four order, invoice and payment classes; excludes the 852 gap and UoM." in text
