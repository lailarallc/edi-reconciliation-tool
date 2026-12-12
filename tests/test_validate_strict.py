"""The tightened recall rule (Shawn's ruling, 2026-12-04; no DB required).

A planted error counts as found only when a flagged row matches it on
partner, order batch and PO; 852 on partner and item; a missing 997 on
partner, batch and the acknowledged document. Each gap test below is a case
the previous validator scored as found. The positive tests keep the new
rule from being vacuous in the other direction.

Inputs to validate():
  ledger entries   — ledger CSV rows plus "batch" (assign_batches, file order)
  mart rows        — partner_id, exception_class, po_number, sku; missing_997
                     rows also carry batch and isa_control_number (the
                     acknowledged document)
  doc index        — (partner code, batch, isa) -> {"pos": set, "sku": str|None}
"""
from __future__ import annotations

import pytest

from corpus.validate import validate


def _entry(cls, partner="kehe", isa="000003017", batch=0, doc_type="856", expected=""):
    return {"partner": partner, "doc_type": doc_type, "isa_control_number": isa,
            "field_path": "t", "expected_value": expected, "actual_value": "t",
            "discrepancy_class": cls, "dollar_impact": "1", "batch": batch}


def _row(cls, partner="KEHE", po=None, sku=None, batch=None, isa=None):
    return {"partner_id": partner, "exception_class": cls, "po_number": po,
            "sku": sku, "batch": batch, "isa_control_number": isa}


def _found(result, cls):
    return result.class_recall[cls].hits == 1 and result.class_recall[cls].misses == 0


# --- 852: partner and item ---------------------------------------------------

def test_852_for_distributor_b_is_not_found_by_a_distributor_a_row():
    entries = [_entry("852-discrepancy", partner="kehe", isa="000003014", doc_type="852")]
    docs = {("KEHE", 0, "000003014"): {"pos": set(), "sku": "CHP-PS-009"}}
    mart = [_row("852_discrepancy", partner="UNFI", sku="CHP-PS-009")]
    r = validate(entries, mart, docs)
    assert not _found(r, "852-discrepancy")
    assert not r.passed


def test_852_is_not_found_by_another_item_of_the_same_partner():
    entries = [_entry("852-discrepancy", partner="kehe", isa="000003014", doc_type="852")]
    docs = {("KEHE", 0, "000003014"): {"pos": set(), "sku": "CHP-PS-009"}}
    mart = [_row("852_discrepancy", partner="KEHE", sku="CHP-AS-001")]
    assert not _found(validate(entries, mart, docs), "852-discrepancy")


def test_852_found_on_partner_and_item():
    entries = [_entry("852-discrepancy", partner="kehe", isa="000003014", doc_type="852")]
    docs = {("KEHE", 0, "000003014"): {"pos": set(), "sku": "CHP-PS-009"}}
    mart = [_row("852_discrepancy", partner="KEHE", sku="CHP-PS-009")]
    assert _found(validate(entries, mart, docs), "852-discrepancy")


# --- 997: partner, batch, acknowledged document --------------------------------

def test_997_for_distributor_b_is_not_found_by_a_distributor_a_row():
    entries = [_entry("997-missing-ack", partner="kehe", isa="000003032", doc_type="997")]
    mart = [_row("missing_997_ack", partner="UNFI", batch=0, isa="000003031")]
    assert not _found(validate(entries, mart, {}), "997-missing-ack")


def test_997_is_not_found_by_the_same_control_number_in_another_batch():
    entries = [_entry("997-missing-ack", partner="kehe", isa="000003032", batch=4, doc_type="997")]
    mart = [_row("missing_997_ack", partner="KEHE", batch=1, isa="000003031")]
    assert not _found(validate(entries, mart, {}), "997-missing-ack")


def test_997_found_on_partner_batch_and_acknowledged_document():
    # The generator numbers each 997 one above the document it acknowledges.
    entries = [_entry("997-missing-ack", partner="kehe", isa="000003032", batch=4, doc_type="997")]
    mart = [_row("missing_997_ack", partner="KEHE", batch=4, isa="000003031")]
    assert _found(validate(entries, mart, {}), "997-missing-ack")


# --- PO classes: partner, batch, PO ------------------------------------------

def test_reused_control_number_resolves_only_to_its_own_batch_po():
    entries = [_entry("short-pay", partner="walmart", isa="000001014", batch=3, doc_type="820")]
    docs = {("WALMARTUS", 0, "000001014"): {"pos": {"PO-ART-000001"}, "sku": None},
            ("WALMARTUS", 3, "000001014"): {"pos": {"PO-ART-000611"}, "sku": None}}
    mart = [_row("short_pay", partner="WALMARTUS", po="PO-ART-000001")]
    assert not _found(validate(entries, mart, docs), "short-pay")


def test_unresolved_control_number_is_a_miss_not_a_partner_level_hit():
    entries = [_entry("mapping-drift", partner="unfi", isa="000002033", batch=2)]
    mart = [_row("ordered_not_asnd", partner="UNFI", po="DPO-UNFI-000500")]
    r = validate(entries, mart, {})
    assert not _found(r, "mapping-drift")
    assert not r.passed


def test_po_row_for_another_partner_does_not_count():
    entries = [_entry("shipped-not-invoiced", partner="kehe", isa="000003017", batch=0)]
    docs = {("KEHE", 0, "000003017"): {"pos": {"DPO-KEHE-000109"}, "sku": None}}
    mart = [_row("qty_mismatch", partner="UNFI", po="DPO-KEHE-000109")]
    r = validate(entries, mart, docs)
    assert r.class_recall["shipped-not-invoiced"].hits == 0


def test_ordered_not_asnd_po_must_belong_to_the_entry_batch():
    entries = [_entry("ordered-not-asnd", partner="kehe", isa="000003239", batch=5,
                      doc_type="850", expected="ASN for PO DPO-KEHE-000109")]
    docs = {("KEHE", 0, "000003239"): {"pos": {"DPO-KEHE-000109"}, "sku": None},
            ("KEHE", 5, "000003239"): {"pos": {"DPO-KEHE-001090"}, "sku": None}}
    mart = [_row("ordered_not_asnd", partner="KEHE", po="DPO-KEHE-000109")]
    assert not _found(validate(entries, mart, docs), "ordered-not-asnd")


@pytest.mark.parametrize("cls,mart_cls,doc_type", [
    ("short-pay", "short_pay", "820"),
    ("shipped-not-invoiced", "qty_mismatch", "856"),
    ("mapping-drift", "ordered_not_asnd", "856"),
])
def test_po_classes_found_on_partner_batch_and_po(cls, mart_cls, doc_type):
    entries = [_entry(cls, partner="unfi", isa="000002009", batch=7, doc_type=doc_type)]
    docs = {("UNFI", 7, "000002009"): {"pos": {"DPO-UNFI-001407"}, "sku": None}}
    mart = [_row(mart_cls, partner="UNFI", po="DPO-UNFI-001407")]
    assert _found(validate(entries, mart, docs), cls)


def test_uom_plant_found_on_its_invoice_po():
    # 0-case tolerance (2026-12-06): a planted UoM error on an 810 is found by a
    # uom_mismatch row on the invoice's own PO, in its batch.
    entries = [_entry("uom-mismatch", partner="walmart", isa="000001054", batch=3, doc_type="810")]
    docs = {("WALMARTUS", 3, "000001054"): {"pos": {"PO-ART-000600"}, "sku": None}}
    mart = [_row("uom_mismatch", partner="WALMARTUS", po="PO-ART-000600")]
    assert _found(validate(entries, mart, docs), "uom-mismatch")
    other = [_row("uom_mismatch", partner="WALMARTUS", po="PO-ART-000601")]
    r = validate(entries, other, docs).class_recall["uom-mismatch"]
    assert r.hits == 0 and r.invisible == 1      # PO resolved, no row: hidden


def test_document_index_reads_invoice_pos():
    from corpus import validate as v
    seen = []
    def q(conn, sql):
        seen.append(sql)
        return []
    orig = v._query
    v._query = q
    try:
        v._load_doc_index(None, "edi_raw")
    finally:
        v._query = orig
    assert "isa_control_number, po_number from edi_raw.edi_810_invoice_lines" in seen[0]


def test_ordered_not_asnd_found_when_po_is_in_its_batch():
    entries = [_entry("ordered-not-asnd", partner="kehe", isa="000003239", batch=5,
                      doc_type="850", expected="ASN for PO DPO-KEHE-001090")]
    docs = {("KEHE", 5, "000003239"): {"pos": {"DPO-KEHE-001090"}, "sku": None}}
    mart = [_row("ordered_not_asnd", partner="KEHE", po="DPO-KEHE-001090")]
    assert _found(validate(entries, mart, docs), "ordered-not-asnd")


# --- batches and the 997 numbering the rule depends on ------------------------

def test_assign_batches_follows_ledger_order():
    from corpus.validate import assign_batches
    seq = [("walmart", "shipped-not-invoiced", "000001004"), ("walmart", "short-pay", "000001014"),
           ("walmart", "997-missing-ack", "000001011"),
           ("walmart", "shipped-not-invoiced", "000001002"),   # class order restarts: batch 1
           ("walmart", "shipped-not-invoiced", "000001009"),
           ("walmart", "shipped-not-invoiced", "000001003"),   # control number restarts: batch 2
           ("kehe", "short-pay", "000003036")]
    entries = [_entry(c, partner=p, isa=i) for p, c, i in seq]
    for e in entries:
        del e["batch"]
    assert [e["batch"] for e in assign_batches(entries)] == [0, 0, 0, 1, 1, 2, 0]


@pytest.mark.parametrize("module,cls,partner,partner_id,po_prefix", [
    ("walmart", "WalmartGenerator", "walmart", "RET-WALMART", "PO-ART-"),
    ("unfi", "UnfiGenerator", "unfi", "DIST-UNFI", "DPO-UNFI-"),
    ("kehe", "KeheGenerator", "kehe", "DIST-KEHE", "DPO-KEHE-"),
])
def test_each_997_is_numbered_one_above_the_document_it_acknowledges(module, cls, partner, partner_id, po_prefix):
    import importlib
    from tests.test_generator import _make_order
    gen = getattr(importlib.import_module(f"corpus.generator.partners.{module}"), cls)()
    orders = [_make_order(f"RO-{i:03d}", partner, partner_id, f"{po_prefix}{i:06d}") for i in range(1, 6)]
    acks = gen.generate(orders, seed=1).documents["997"]
    assert acks
    for doc in acks:
        isa = int(next(s for s in doc.split("\n") if s.startswith("ISA*")).rstrip("~").split("*")[13])
        ak1 = int(next(s for s in doc.split("\n") if s.startswith("AK1*")).rstrip("~").split("*")[2])
        assert ak1 == isa - 1


# --- 852 cuts per item (ruling 2026-12-05) -----------------------------------

def _cut(sku, pct, isa="000003014"):
    e = _entry("852-discrepancy", partner="kehe", isa=isa, doc_type="852")
    e["field_path"] = f"ZA.quantity_sold[sku={sku};item_cut_pct={pct:.4f}]"
    return e


def test_852_cut_names_its_item_not_line_one():
    docs = {("KEHE", 0, "000003014"): {"pos": set(), "sku": "CHP-AS-001"}}
    mart = [_row("852_discrepancy", partner="KEHE", sku="CHP-PS-009")]
    assert _found(validate([_cut("CHP-PS-009", 0.09)], mart, docs), "852-discrepancy")
    assert not _found(validate([_cut("CHP-AS-002", 0.09)], mart, docs), "852-discrepancy")


def test_852_cut_above_the_line_not_flagged_is_a_miss():
    r = validate([_cut("CHP-PS-009", 0.0501)], [], {})
    assert r.class_recall["852-discrepancy"].misses == 1 and not r.passed


def test_852_cut_at_or_below_the_line_is_expected_invisible():
    for pct in (0.02, 0.05):
        r = validate([_cut("CHP-PS-009", pct)], [], {})
        cr = r.class_recall["852-discrepancy"]
        assert cr.invisible == 1 and cr.misses == 0 and r.passed


def test_852_item_summary_counts_items_not_lines():
    from corpus.validate import summarize_852
    entries = [_cut("A", 0.09), _cut("A", 0.09, isa="000003020"), _cut("B", 0.03), _cut("C", 0.12)]
    mart = [_row("852_discrepancy", partner="KEHE", sku="A")]
    s = summarize_852(entries, validate(entries, mart, {}))
    assert s == {"items_cut": 3, "above_line": 2, "found": 1, "below_line": 1}


def test_assign_batches_keeps_several_cut_lines_of_one_852_together():
    from corpus.validate import assign_batches
    seq = [("kehe", "852-discrepancy", "000003014"), ("kehe", "852-discrepancy", "000003014"),
           ("kehe", "852-discrepancy", "000003020"),
           ("kehe", "852-discrepancy", "000003014")]   # control number steps back: batch 1
    entries = [_entry(c, partner=p, isa=i) for p, c, i in seq]
    for e in entries:
        del e["batch"]
    assert [e["batch"] for e in assign_batches(entries)] == [0, 0, 0, 1]


def test_recall_table_says_sni_plants_are_found_as_quantity_mismatch():
    from corpus.validate import format_report, format_side_by_side
    entries = [_entry("shipped-not-invoiced", partner="unfi", isa="000002009", batch=7, doc_type="856")]
    docs = {("UNFI", 7, "000002009"): {"pos": {"DPO-UNFI-001407"}, "sku": None}}
    r = validate(entries, [_row("qty_mismatch", partner="UNFI", po="DPO-UNFI-001407")], docs)
    note = ("Note: planted shipped-not-invoiced errors are found as quantity mismatch "
            "(1 as quantity mismatch): the quantity check runs first.")
    assert note in format_report(r)
    assert note in format_side_by_side(r, r)


def test_no_found_as_note_when_a_class_is_found_as_itself():
    from corpus.validate import format_report
    entries = [_entry("short-pay", partner="unfi", isa="000002009", batch=7, doc_type="820")]
    docs = {("UNFI", 7, "000002009"): {"pos": {"DPO-UNFI-001407"}, "sku": None}}
    r = validate(entries, [_row("short_pay", partner="UNFI", po="DPO-UNFI-001407")], docs)
    assert "Note:" not in format_report(r)


# --- hidden-behind and miss notes (owner ruling 2026-12-06) -------------------

def test_recall_table_says_sni_plants_hidden_behind_a_uom_flag():
    from corpus.validate import format_report
    entries = [_entry("shipped-not-invoiced", partner="unfi", isa="000002009", batch=7, doc_type="856"),
               _entry("shipped-not-invoiced", partner="unfi", isa="000002011", batch=7, doc_type="856")]
    docs = {("UNFI", 7, "000002009"): {"pos": {"DPO-UNFI-001407"}, "sku": None},
            ("UNFI", 7, "000002011"): {"pos": {"DPO-UNFI-001409"}, "sku": None}}
    mart = [_row("uom_mismatch", partner="UNFI", po="DPO-UNFI-001407"),
            _row("short_pay", partner="UNFI", po="DPO-UNFI-001409")]
    r = validate(entries, mart, docs)
    assert r.class_recall["shipped-not-invoiced"].invisible == 2 and r.passed
    assert ("Note: 1 planted shipped-not-invoiced errors show only a uom mismatch flag "
            "on their PO, not their own. 1 more show no flag that would hide them.") in format_report(r)


def test_no_hidden_behind_claim_when_no_plant_is_hidden():
    """Multi-flag (2026-12-09): with nothing hidden behind another flag, the note
    names only the plants that show no flag, not "0 ... hidden behind"."""
    from corpus.validate import format_report
    entries = [_entry("shipped-not-invoiced", partner="unfi", isa="000002011", batch=7, doc_type="856")]
    docs = {("UNFI", 7, "000002011"): {"pos": {"DPO-UNFI-001409"}, "sku": None}}
    rep = format_report(validate(entries, [_row("short_pay", partner="UNFI", po="DPO-UNFI-001409")], docs))
    assert ("Note: 1 planted shipped-not-invoiced errors are invisible and show no flag "
            "that would hide them.") in rep
    assert "hidden behind" not in rep


def test_recall_table_names_the_cause_of_a_miss_that_shares_its_po():
    from corpus.validate import format_report
    entries = [_entry("mapping-drift", partner="walmart", isa="000001004", batch=3, doc_type="856"),
               _entry("uom-mismatch", partner="walmart", isa="000001005", batch=3, doc_type="810")]
    docs = {("WALMARTUS", 3, "000001004"): {"pos": {"PO-ART-004452"}, "sku": None},
            ("WALMARTUS", 3, "000001005"): {"pos": {"PO-ART-004452"}, "sku": None}}
    r = validate(entries, [_row("uom_mismatch", partner="WALMARTUS", po="PO-ART-004452")], docs)
    assert not r.passed and r.class_recall["mapping-drift"].misses == 1
    assert ("Note: 1 planted mapping-drift errors are missed (0 of 1 found); 1 of them sit on a PO "
            "that carries another planted error: two planted errors on one line of a split "
            "shipment.") in format_report(r)


def test_a_miss_alone_on_its_po_gets_no_cause():
    from corpus.validate import format_report
    entries = [_entry("mapping-drift", partner="walmart", isa="000001004", batch=3, doc_type="856")]
    docs = {("WALMARTUS", 3, "000001004"): {"pos": {"PO-ART-004452"}, "sku": None}}
    rep = format_report(validate(entries, [], docs))
    assert "0 of them sit on a PO that carries another planted error." in rep
    assert "split shipment" not in rep
