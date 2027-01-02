"""Integration tests for the U5 dbt matching models.

These tests require:
  1. A live Postgres instance with DATABASE_URL or POSTGRES_* env vars.
  2. The corpus loader to have run (load_corpus or `make parse`).
  3. The dbt models to have run (`dbt run --select marts`).

All tests are marked @pytest.mark.integration and skipped without DB credentials.
They query the materialized dbt tables directly via psycopg2.

Run with:
    pytest tests/test_matching.py -m integration
"""
from __future__ import annotations

import os

import pytest

# ---------------------------------------------------------------------------
# Skip helpers
# ---------------------------------------------------------------------------

def _has_db() -> bool:
    return bool(
        os.environ.get("DATABASE_URL")
        or (os.environ.get("POSTGRES_USER") and os.environ.get("POSTGRES_PASSWORD"))
    )


def _connect():
    import psycopg2
    url = os.environ.get("DATABASE_URL")
    if url:
        return psycopg2.connect(url)
    return psycopg2.connect(
        host=os.environ.get("POSTGRES_HOST", "localhost"),
        port=int(os.environ.get("POSTGRES_PORT", "5432")),
        user=os.environ["POSTGRES_USER"],
        password=os.environ.get("POSTGRES_PASSWORD", ""),
        dbname=os.environ.get("POSTGRES_DB", "cinderhaven"),
    )


def _query(sql: str) -> list[dict]:
    """Run a read-only query; return list of dicts."""
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]
    finally:
        conn.close()


def _scalar(sql: str):
    """Return the first cell of the first row."""
    rows = _query(sql)
    if not rows:
        return None
    return next(iter(rows[0].values()))


# ---------------------------------------------------------------------------
# int_document_links
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.skipif(not _has_db(), reason="No database credentials")
class TestDocumentLinks:
    def test_all_856_resolve_to_po(self):
        """Every ASN should resolve to a PO via po_direct — no orphans from 856."""
        orphan_856 = _scalar("""
            select count(*)
            from edi_marts.int_document_links
            where document_type = '856' and resolution_path = 'orphan'
        """)
        assert orphan_856 == 0, f"Expected 0 orphan 856s, got {orphan_856}"

    def test_invoice_fallback_used_for_unfi_820(self):
        """UNFI 820s that omit REF*PO should be resolved via invoice fallback."""
        fallback = _scalar("""
            select count(*)
            from edi_marts.int_document_links
            where document_type = '820'
              and resolution_path = 'invoice_fallback'
        """)
        assert fallback >= 1, "UNFI 820s without REF*PO should produce at least one invoice_fallback row"

    def test_resolution_path_values_are_valid(self):
        """All resolution paths must be one of the accepted values."""
        invalid = _scalar("""
            select count(*)
            from edi_marts.int_document_links
            where resolution_path not in ('po_direct', 'invoice_fallback', 'orphan')
        """)
        assert invalid == 0, f"Found {invalid} rows with invalid resolution_path"

    def test_link_table_is_not_empty(self):
        total = _scalar("select count(*) from edi_marts.int_document_links")
        assert total > 0, "int_document_links should have rows after corpus load"


# ---------------------------------------------------------------------------
# int_four_way_match
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.skipif(not _has_db(), reason="No database credentials")
class TestFourWayMatch:
    def test_match_status_values_are_valid(self):
        valid = {
            'matched', 'ordered_not_asnd', 'asnd_not_invoiced',
            'shipped_not_invoiced', 'invoiced_not_paid', 'short_pay',
            'uom_mismatch', 'qty_mismatch',
        }
        rows = _query("select distinct match_status from edi_marts.int_four_way_match")
        for row in rows:
            assert row['match_status'] in valid, \
                f"Unexpected match_status: {row['match_status']}"

    def test_matched_rows_have_no_delta(self):
        """Rows with match_status='matched' should have negligible deltas."""
        bad = _scalar("""
            select count(*)
            from edi_marts.int_four_way_match
            where match_status = 'matched'
              and (
                abs(ordered_vs_shipped_delta)    > 1
                or abs(shipped_vs_invoiced_delta) > 1
                or abs(invoice_vs_paid_delta)     > 5
              )
        """)
        assert bad == 0, \
            f"{bad} 'matched' rows exceed tolerance thresholds"

    def test_exception_rows_produce_nonzero_delta(self):
        """Every non-matched, non-operational row should have a meaningful delta."""
        bad = _scalar("""
            select count(*)
            from edi_marts.int_four_way_match
            where match_status not in ('matched', 'asnd_not_invoiced', 'invoiced_not_paid')
              and ordered_vs_shipped_delta = 0
              and shipped_vs_invoiced_delta = 0
              and invoice_vs_paid_delta = 0
        """)
        assert bad == 0, \
            f"{bad} exception rows have zero delta across all columns"

    def test_po_lines_present(self):
        total = _scalar("select count(*) from edi_marts.int_four_way_match")
        assert total > 0, "int_four_way_match should have rows after corpus load"

    def test_null_shipped_uom_not_classified_as_uom_mismatch(self):
        """A row with NULL shipped_uom must not be classified as uom_mismatch.

        NULL UoM is treated as 'same as PO UoM': no conversion in normalization,
        and the explicit `is not null` guard in classification keeps it out of
        the uom_mismatch branch.
        """
        bad = _scalar("""
            select count(*)
            from edi_marts.int_four_way_match
            where shipped_uom is null
              and match_status = 'uom_mismatch'
        """)
        assert bad == 0, \
            f"{bad} rows have NULL shipped_uom but are classified as uom_mismatch"

    def test_non_twelve_case_packs_do_not_read_as_over_invoiced(self):
        """24- and 6-count SKUs invoiced in eaches must normalize to whole
        ordered cases. With a flat 12 they read as 2x / 0.5x the order."""
        bad = _scalar("""
            select count(*)
            from edi_marts.int_four_way_match f
            join edi_staging.sku_case_packs cp on cp.sku = f.sku
            where f.partner_id = 'WALMARTUS'
              and cp.case_pack != 12
              and f.has_invoice
              and f.invoiced_qty = f.ordered_qty * cp.case_pack
              and abs(f.ordered_qty - f.invoiced_qty_normalized) > 1
        """)
        assert bad == 0, f"{bad} exact-eaches invoices for non-12 packs normalize away from the order"

    def test_uom_leg_set_exactly_on_uom_flagged_rows(self):
        """Multi-flag (2026-12-09): uom_leg is set wherever the UoM flag is,
        which includes every line whose main status is uom_mismatch."""
        bad = _scalar("""
            select count(*) from edi_marts.int_four_way_match
            where is_uom_mismatch != (uom_leg is not null)
               or (match_status = 'uom_mismatch' and not is_uom_mismatch)
        """)
        assert bad == 0

    def test_first_flag_is_the_main_status_where_that_is_a_line_class(self):
        bad = _scalar("""
            select count(*) from edi_marts.int_four_way_match
            where match_status in ('ordered_not_asnd', 'uom_mismatch', 'qty_mismatch', 'shipped_not_invoiced')
              and first_flag is distinct from match_status
        """)
        assert bad == 0

    def test_a_line_can_carry_more_than_one_flag(self):
        """Multi-flag (2026-12-09): checks after the main status still run."""
        multi = _scalar("""
            select count(*) from edi_marts.int_four_way_match
            where match_status = 'qty_mismatch' and is_shipped_not_invoiced
        """)
        assert multi > 0

    def test_a_credited_and_rebilled_order_counts_its_invoice_once(self):
        """Ruling 2026-12-05: original + credit memo + rebill is invoiced once,
        so each line's invoiced quantity equals the rebill's."""
        wrong = _scalar("""
            with rb as (
                select i.partner_id, i.po_number, i.sku, sum(i.quantity) q
                from edi_staging.stg_810_invoices i
                where not i.is_credit
                  and i.invoice_number in (select invoice_number from edi_staging.stg_810_invoices
                                           where not is_credit)
                  and i.invoice_number not in (select original_invoice_number from edi_staging.stg_810_invoices
                                               where is_credit and original_invoice_number is not null)
                  and i.po_number in (select po_number from edi_staging.stg_810_invoices where is_credit)
                group by 1, 2, 3)
            select count(*) from rb join edi_marts.int_four_way_match f using (partner_id, po_number, sku)
            where f.invoiced_qty <> rb.q
        """)
        credited = _scalar("select count(distinct po_number) from edi_staging.stg_810_invoices where is_credit")
        assert credited > 0
        assert wrong == 0

    def test_walmart_uom_normalization(self):
        """Walmart 810 invoices in EA; after normalization matched rows should exist."""
        matched = _scalar("""
            select count(*)
            from edi_marts.int_four_way_match
            where partner_id = 'WALMARTUS'
              and match_status = 'matched'
        """)
        # Walmart corpus always has some clean orders — expect at least one matched row
        assert matched >= 1, "Walmart corpus should have at least one matched row after UoM normalization"


# ---------------------------------------------------------------------------
# int_852_match
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.skipif(not _has_db(), reason="No database credentials")
class TestMatch852:
    def test_model_is_not_empty(self):
        total = _scalar("select count(*) from edi_marts.int_852_match")
        assert total > 0, "int_852_match should have rows after corpus load"

    def test_unfi_kehe_have_852_rows(self):
        """UNFI and KeHE generate 852 sell-through; Walmart does not."""
        unfi = _scalar("""
            select count(*) from edi_marts.int_852_match where partner_id = 'UNFI'
        """)
        assert unfi > 0, "UNFI should have 852 activity rows"

    def test_delta_calculation_is_correct(self):
        """delta_qty = total_reported_qty - total_shipped_qty.

        Until 2026-12-04 this queried reported_qty and shipped_qty, columns
        int_852_match has never had, so it errored instead of testing.
        """
        bad = _scalar("""
            select count(*)
            from edi_marts.int_852_match
            where delta_qty != total_reported_qty - total_shipped_qty
        """)
        assert bad == 0, f"{bad} rows have incorrect delta_qty calculation"

    def test_has_discrepancy_flag_consistent(self):
        """has_discrepancy is true iff the UNEXPLAINED gap exceeds 5% of
        purchases, ASN-shipped plus explained (ruling 2026-12-05; before that
        |delta| > 5% of ASN-shipped, and before 2026-12-04 any nonzero delta)."""
        bad = _scalar("""
            select count(*)
            from edi_marts.int_852_match
            where has_discrepancy != (abs(unexplained_qty)
                                      > 0.05 * (total_shipped_qty + explained_qty))
        """)
        assert bad == 0, f"{bad} rows have inconsistent has_discrepancy flag"

    def test_gap_splits_into_explained_and_unexplained(self):
        bad = _scalar("""select count(*) from edi_marts.int_852_match
                         where delta_qty != explained_qty + unexplained_qty""")
        assert bad == 0

    def test_explained_part_is_the_lines_already_reported_without_asn(self):
        bad = _scalar("""
            with e as (select f.partner_id, f.sku, sum(f.ordered_qty * cp.case_pack) q   -- eaches (2026-12-06)
                       from edi_marts.int_four_way_match f join edi_staging.sku_case_packs cp using (sku)
                       where f.match_status = 'ordered_not_asnd' and f.po_uom = 'CA' group by 1, 2)
            select count(*) from edi_marts.int_852_match m left join e using (partner_id, sku)
            where m.explained_qty != coalesce(e.q, 0)
        """)
        assert bad == 0

    def test_852_dollars_count_only_the_unexplained_part(self):
        """The explained part is already counted under ordered_not_asnd."""
        bad = _scalar("""
            select count(*) from edi_marts.fct_exceptions f
            join edi_marts.int_852_match m using (partner_id, sku)
            join (select i.partner_id, i.sku,                           -- price per each (2026-12-06)
                         avg(i.unit_price / case when i.unit_of_measure = 'CA' then cp.case_pack else 1 end) p
                  from edi_staging.stg_810_invoices i join edi_staging.sku_case_packs cp using (sku)
                  group by 1, 2) a
              using (partner_id, sku)
            where f.exception_class = '852_discrepancy'
              and abs(f.dollar_impact - abs(m.unexplained_qty) * a.p) > 0.01
        """)
        assert bad == 0


# ---------------------------------------------------------------------------
# int_997_match
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.skipif(not _has_db(), reason="No database credentials")
class TestMatch997:
    def test_model_is_not_empty(self):
        total = _scalar("select count(*) from edi_marts.int_997_match")
        assert total > 0, "int_997_match should have rows (outbound docs)"

    def test_a_full_read_finishes_within_60_seconds(self):
        """The dashboard reads this view on every page load. The first
        one-row-per-document version (lateral join) rescanned every 997 for
        each document and took 31+ minutes for one read on production."""
        import psycopg2
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute("set statement_timeout = '60s'")
                try:
                    cur.execute("select count(*) from edi_marts.int_997_match where ack_missing_or_late")
                except psycopg2.errors.QueryCanceled:
                    pytest.fail("int_997_match took over 60 s for one full read")
                assert cur.fetchone()[0] >= 0
        finally:
            conn.close()

    def test_one_row_per_outbound_document(self):
        """ISA numbers recur across generator chunks; a 997 join must not fan
        a document out to one row per chunk (487,211 rows before 2026-12-04)."""
        dupes = _scalar("""
            select count(*) from (
                select partner_id, document_type, isa_control_number, doc_date
                from edi_marts.int_997_match
                group by 1, 2, 3, 4
                having count(*) > 1
            ) d
        """)
        assert dupes == 0, f"{dupes} outbound documents appear more than once"

    def test_an_ack_dated_before_the_document_never_acknowledges_it(self):
        early = _scalar("""
            select count(*) from edi_marts.int_997_match
            where ack_date < doc_date
        """)
        assert early == 0, f"{early} documents matched to a 997 dated before them"

    def test_missing_997_rows_in_mart_equal_unacked_documents(self):
        mart = _scalar("select count(*) from edi_marts.fct_exceptions where exception_class = 'missing_997_ack'")
        docs = _scalar("select count(*) from edi_marts.int_997_match where ack_missing_or_late")
        assert mart == docs

    def test_ack_status_values_are_valid(self):
        valid = {'accepted', 'accepted_with_errors', 'rejected', 'no_ack'}
        rows = _query("select distinct ack_status from edi_marts.int_997_match")
        for row in rows:
            assert row['ack_status'] in valid, \
                f"Unexpected ack_status: {row['ack_status']}"

    def test_clean_corpus_has_accepted_acks(self):
        """In a corpus with no injected 997-missing discrepancies, all acks are accepted."""
        accepted = _scalar("""
            select count(*) from edi_marts.int_997_match where ack_status = 'accepted'
        """)
        assert accepted >= 1, "clean corpus should have at least one accepted 997 ACK"

    def test_997_ack_at_48h_boundary_is_not_late(self):
        """An ACK dated exactly D+2 must not be flagged late under the interval '48 hours' rule.

        date '2024-01-01' + interval '48 hours' = timestamp '2024-01-03 00:00'.
        date '2024-01-03' casts to the same midnight timestamp — the > test is false
        (equal, not greater), so the ACK is on-time.
        """
        is_late = _scalar("""
            select date '2024-01-03' > date '2024-01-01' + interval '48 hours'
        """)
        assert is_late is False, \
            "ACK on day D+2 should not be flagged late under the 48-hour interval rule"

    def test_997_ack_past_48h_is_late(self):
        """An ACK dated D+3 must be flagged late."""
        is_late = _scalar("""
            select date '2024-01-04' > date '2024-01-01' + interval '48 hours'
        """)
        assert is_late is True, \
            "ACK on day D+3 should be flagged late under the 48-hour interval rule"


# ---------------------------------------------------------------------------
# fct_exceptions
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.skipif(not _has_db(), reason="No database credentials")
class TestFctExceptions:
    def test_dollar_impact_is_non_negative(self):
        """Every class but shipped_not_invoiced carries dollar_impact >= 0.

        shipped_not_invoiced is signed by design (2026-07 signed-impact fix,
        see the fct_exceptions header): positive = under-billed, negative =
        over-invoiced, and exposure sums abs() so directions never net.
        """
        bad = _scalar("""
            select count(*)
            from edi_marts.fct_exceptions
            where dollar_impact < 0
              and exception_class != 'shipped_not_invoiced'
        """)
        assert bad == 0, f"{bad} rows outside shipped_not_invoiced have negative dollar_impact"

    def test_exception_classes_are_valid(self):
        valid = {
            'ordered_not_asnd', 'shipped_not_invoiced', 'short_pay',
            'uom_mismatch', 'qty_mismatch', '852_discrepancy', 'missing_997_ack',
        }
        rows = _query("select distinct exception_class from edi_marts.fct_exceptions")
        for row in rows:
            assert row['exception_class'] in valid, \
                f"Unexpected exception_class: {row['exception_class']}"

    def test_missing_997_ack_has_zero_dollar_impact(self):
        """997 missing ACK is operational exposure — dollar_impact must be 0."""
        bad = _scalar("""
            select count(*)
            from edi_marts.fct_exceptions
            where exception_class = 'missing_997_ack'
              and dollar_impact != 0
        """)
        assert bad == 0, \
            f"{bad} missing_997_ack rows have non-zero dollar_impact"

    def test_short_pay_has_dispute_window_30_days(self):
        """Short-pay dispute window is always 30 days."""
        bad = _scalar("""
            select count(*)
            from edi_marts.fct_exceptions
            where exception_class = 'short_pay'
              and dispute_window_days != 30
        """)
        assert bad == 0, \
            f"{bad} short_pay rows have wrong dispute_window_days"

    def test_chargeback_exceptions_have_60_day_window(self):
        """Chargeback classes (ordered_not_asnd, shipped_not_invoiced, uom/qty mismatch) use 60-day window."""
        bad = _scalar("""
            select count(*)
            from edi_marts.fct_exceptions
            where exception_class in (
                'ordered_not_asnd', 'shipped_not_invoiced',
                'uom_mismatch', 'qty_mismatch'
            )
            and dispute_window_days != 60
        """)
        assert bad == 0, \
            f"{bad} chargeback exception rows have wrong dispute_window_days"

    def test_injected_discrepancies_appear_in_mart(self):
        """Corpus with injected discrepancies should produce at least one exception row."""
        total = _scalar("select count(*) from edi_marts.fct_exceptions")
        # Default injection rate is > 0, so at least one exception should exist.
        assert total > 0, "corpus generated with default injection rate should have at least one exception"

    def test_short_pay_no_invoice_duplicates(self):
        """Each invoice_number must appear at most once in short_pay exceptions.

        invoice_amount is a document-level total replicated on every SKU row.
        Without deduplication an N-SKU invoice contributes N× the true delta.
        """
        dups = _scalar("""
            select count(*)
            from (
                select partner_id, invoice_number
                from edi_marts.fct_exceptions
                where exception_class = 'short_pay'
                  and invoice_number is not null
                group by partner_id, invoice_number
                having count(*) > 1
            ) dupes
        """)
        assert dups == 0, \
            f"Found {dups} (partner_id, invoice_number) pairs with multiple short_pay rows — indicates N× double-counting"

    def test_short_pay_rows_equal_short_paid_invoices(self):
        """Short pay is a second flag (ruling 2026-12-05): one row per invoice
        with any flagged line, whatever that line's main status."""
        flagged = _scalar("""select count(*) from (select distinct partner_id, invoice_number
                             from edi_marts.int_four_way_match where is_short_pay) x""")
        rows = _scalar("select count(*) from edi_marts.fct_exceptions where exception_class = 'short_pay'")
        assert rows == flagged

    def test_short_pay_is_found_behind_an_earlier_status(self):
        """A line paid short and also failing an earlier check still flags short pay."""
        hidden = _scalar("""select count(*) from edi_marts.int_four_way_match
                            where is_short_pay and match_status <> 'short_pay'""")
        assert hidden > 0

    def test_line_class_rows_equal_their_flags(self):
        """Multi-flag (2026-12-09): each line class has one row per flagged line,
        whatever the line's main status. (Until then: one per main status.)"""
        flags = {"ordered_not_asnd": "not has_asn", "uom_mismatch": "is_uom_mismatch",
                 "qty_mismatch": "is_qty_mismatch", "shipped_not_invoiced": "is_shipped_not_invoiced"}
        for cls, flag in flags.items():
            fct = _scalar(f"select count(*) from edi_marts.fct_exceptions where exception_class = '{cls}'")
            fw = _scalar(f"select count(*) from edi_marts.int_four_way_match where {flag}")
            assert fct == fw, cls

    def test_main_status_rows_keep_their_dollars(self):
        """A row whose class is the line's main status carries the line's dollars,
        so every class's dollars on main-status rows are what they were before."""
        bad = _scalar("""
            select count(*) from edi_marts.fct_exceptions
            where exception_class = match_status
              and (not dollars_counted or dollar_impact != flag_dollars)
        """)
        assert bad == 0

    def test_a_later_flag_on_a_line_carries_no_dollars(self):
        """A line's dollars count once (2026-12-09): later flags have dollar_impact 0."""
        bad = _scalar("""
            select count(*) from edi_marts.fct_exceptions
            where not dollars_counted and dollar_impact != 0
        """)
        later = _scalar("select count(*) from edi_marts.fct_exceptions where not dollars_counted")
        assert bad == 0 and later > 0

    def test_each_line_counts_its_quantity_dollars_at_most_once(self):
        bad = _scalar("""
            with counted as (
                select partner_id, po_number, sku, count(*) n
                from edi_marts.fct_exceptions
                where dollars_counted
                  and exception_class in ('ordered_not_asnd', 'uom_mismatch', 'qty_mismatch', 'shipped_not_invoiced')
                group by 1, 2, 3),
            lines as (
                select partner_id, po_number, sku, count(*) n
                from edi_marts.int_four_way_match group by 1, 2, 3)
            select count(*) from counted c join lines l using (partner_id, po_number, sku)
            where c.n > l.n
        """)
        assert bad == 0

    def test_chargeback_classes_have_dispute_anchor(self):
        """ordered_not_asnd, shipped_not_invoiced, uom_mismatch, qty_mismatch must
        have a non-null dispute_date_anchor now that date columns are wired."""
        bad = _scalar("""
            select count(*)
            from edi_marts.fct_exceptions
            where exception_class in (
                'ordered_not_asnd', 'shipped_not_invoiced',
                'uom_mismatch', 'qty_mismatch'
            )
            and dispute_date_anchor is null
        """)
        assert bad == 0, \
            f"{bad} chargeback exception rows still have null dispute_date_anchor"

    def test_dispute_urgent_matches_computed_expiry(self):
        """Every row whose dispute window has already passed must be marked dispute_urgent."""
        bad = _scalar("""
            select count(*)
            from edi_marts.fct_exceptions
            where dispute_date_anchor is not null
              and dispute_window_days is not null
              and (dispute_date_anchor + dispute_window_days * interval '1 day')::date < current_date
              and dispute_urgent = false
        """)
        assert bad == 0, \
            f"{bad} rows have an expired dispute window but dispute_urgent = false"
