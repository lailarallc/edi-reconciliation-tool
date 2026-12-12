{{
  config(materialized='table')
}}

-- Exception mart: all discrepancy classes in a single fact table, dollar-ranked.
--
-- exception_class values (matches ledger DiscrepancyClass enum):
--   ordered_not_asnd        — 850 line with no 856 match
--   shipped_not_invoiced    — shipped qty > invoiced qty beyond tolerance
--   short_pay               — invoice amount > payment amount beyond tolerance
--   uom_mismatch            — UoM divergence between 850 and 856/810
--   qty_mismatch            — quantity variance (ordered vs shipped) outside tolerance
--   852_discrepancy         — sell-through ≠ shipped quantity for the period
--   missing_997_ack         — outbound document unacknowledged within 48-hour window
--
-- dollar_impact:
--   shipped_not_invoiced is SIGNED: positive = under-billed (brand owed),
--   negative = over-invoiced (credit risk). Other revenue-affecting classes
--   carry a positive dollar_impact. Aggregations must not net directions —
--   sum abs() for exposure. missing_997_ack is operational only — 0.
--
-- More than one flag per line (2026-12-09): the four line classes
-- (ordered_not_asnd, uom_mismatch, qty_mismatch, shipped_not_invoiced) each
-- read their own flag in int_four_way_match, so one line can be several rows.
-- A line's dollars count once, on its first flag (int_four_way_match.first_flag):
--   flag_dollars    — this flag's own gap, whether or not it is counted
--   dollars_counted — true on the row that carries the line's dollars
--   dollar_impact   — flag_dollars where dollars_counted, else 0
-- so every sum of dollar_impact counts a line once. Short pay, 852 and 997
-- rows carry their dollars as before (dollars_counted true).
--
-- dispute_window:
--   short_pay: 30 days from payment_date (820 date)
--   chargebacks (shipped_not_invoiced, ordered_not_asnd, uom_mismatch): 60 days from doc date
--   others: null

with

four_way as (
    select * from {{ ref('int_four_way_match') }}
),

match_852 as (
    select * from {{ ref('int_852_match') }}
),

match_997 as (
    select * from {{ ref('int_997_match') }}
),

-- Pre-aggregate to avoid correlated subqueries that scan raw tables per row
latest_payment as (
    select partner_id, rmr_invoice_number, max(payment_date)::date as max_payment_date
    from {{ ref('stg_820_remittances') }}
    group by partner_id, rmr_invoice_number
),

-- Price per each: the 852 gap is in eaches (2026-12-06), and 810 prices are
-- per case on case lines.
avg_invoice_price as (
    select i.partner_id, i.sku,
           avg(i.unit_price / case when i.unit_of_measure = 'CA' then coalesce(cp.case_pack, 12) else 1 end)
               as avg_price
    from {{ ref('stg_810_invoices') }} i
    left join {{ ref('sku_case_packs') }} cp using (sku)
    group by i.partner_id, i.sku
),

-- ---------------------------------------------------------------------------
-- ordered_not_asnd: PO line with no ASN
-- ---------------------------------------------------------------------------
ordered_not_asnd as (
    select
        partner_id,
        po_number,
        sku,
        'ordered_not_asnd'                          as exception_class,
        ordered_qty * unit_price                    as flag_dollars,
        60                                          as dispute_window_days,
        -- no ASN exists for this class, so asn_date is NULL; use PO date instead
        po_date                                     as dispute_date_anchor,
        null::text                                  as invoice_number,
        match_status,
        first_flag = 'ordered_not_asnd'             as dollars_counted
    from four_way
    where not has_asn
),

-- ---------------------------------------------------------------------------
-- shipped_not_invoiced: shipped qty ≠ invoiced qty beyond tolerance.
-- Positive dollar_impact = under-billed (shipped > invoiced, brand owed money).
-- Negative dollar_impact = over-invoiced (invoiced > shipped, credit risk).
-- ---------------------------------------------------------------------------
shipped_not_invoiced as (
    select
        partner_id,
        po_number,
        sku,
        'shipped_not_invoiced'                      as exception_class,
        shipped_vs_invoiced_delta * unit_price       as flag_dollars,
        60                                          as dispute_window_days,
        -- clock from ship date: brand shipped, discrepancy originates at the dock
        asn_date                                    as dispute_date_anchor,
        invoice_number,
        match_status,
        first_flag = 'shipped_not_invoiced'         as dollars_counted
    from four_way
    where is_shipped_not_invoiced
),

-- ---------------------------------------------------------------------------
-- short_pay: invoice amount > amount paid (beyond tolerance)
-- ---------------------------------------------------------------------------
short_pay as (
    -- One row per invoice_number: invoice_amount is the document total replicated
    -- on every SKU row, so without deduplication the delta is counted N times for
    -- an N-SKU invoice. DISTINCT ON (partner_id, invoice_number) keeps the first
    -- alphabetical SKU as a representative row — po_number/sku are display-only.
    select distinct on (f.partner_id, f.invoice_number)
        f.partner_id,
        f.po_number,
        f.sku,
        'short_pay'                                 as exception_class,
        abs(f.invoice_vs_paid_delta)                as flag_dollars,
        30                                          as dispute_window_days,
        lp.max_payment_date                         as dispute_date_anchor,
        f.invoice_number,
        f.match_status,
        true                                        as dollars_counted
    from four_way f
    left join latest_payment lp
        on lp.partner_id         = f.partner_id
       and lp.rmr_invoice_number = f.invoice_number
    -- second flag, not match_status: a short pay behind an earlier status still counts
    where f.is_short_pay
    order by f.partner_id, f.invoice_number, f.sku
),

-- ---------------------------------------------------------------------------
-- uom_mismatch: UoM divergence flags
-- ---------------------------------------------------------------------------
uom_mismatch as (
    select
        partner_id,
        po_number,
        sku,
        'uom_mismatch'                              as exception_class,
        -- the leg that diverged: 856 (shipped) or 810 (invoiced) vs ordered
        abs(case when uom_leg = '810' then ordered_vs_invoiced_delta
                 else ordered_vs_shipped_delta end) * unit_price as flag_dollars,
        60                                          as dispute_window_days,
        -- clock from ship date: UoM divergence is detected from the ASN documents.
        -- A line with no ASN (810-leg flag behind missing ASN, 2026-12-09) uses
        -- the PO date, as ordered_not_asnd does.
        coalesce(asn_date, po_date)                 as dispute_date_anchor,
        invoice_number,
        match_status,
        first_flag = 'uom_mismatch'                 as dollars_counted
    from four_way
    where is_uom_mismatch
),

-- ---------------------------------------------------------------------------
-- qty_mismatch: quantity variance (ordered vs shipped) outside tolerance
-- ---------------------------------------------------------------------------
qty_mismatch as (
    select
        partner_id,
        po_number,
        sku,
        'qty_mismatch'                              as exception_class,
        abs(ordered_vs_shipped_delta) * unit_price  as flag_dollars,
        60                                          as dispute_window_days,
        -- clock from ship date: quantity variance is a shipment-vs-order issue
        asn_date                                    as dispute_date_anchor,
        invoice_number,
        match_status,
        first_flag = 'qty_mismatch'                 as dollars_counted
    from four_way
    where is_qty_mismatch
),

-- ---------------------------------------------------------------------------
-- 852_discrepancy: sell-through ≠ shipped
-- ---------------------------------------------------------------------------
exc_852 as (
    select
        m.partner_id,
        null::text                                  as po_number,
        m.sku,
        '852_discrepancy'                           as exception_class,
        -- unexplained gap × avg 810 unit price; the explained part is already
        -- counted under ordered_not_asnd (ruling 2026-12-05)
        abs(m.unexplained_qty) * coalesce(p.avg_price, 0) as flag_dollars,
        null::integer                               as dispute_window_days,
        null::date                                  as dispute_date_anchor,
        null::text                                  as invoice_number,
        '852_discrepancy'                           as match_status,
        true                                        as dollars_counted
    from match_852 m
    left join avg_invoice_price p
        on p.partner_id = m.partner_id
       and p.sku        = m.sku
    where m.has_discrepancy
),

-- ---------------------------------------------------------------------------
-- missing_997_ack: outbound document without ACK within window
-- ---------------------------------------------------------------------------
exc_997 as (
    select
        partner_id,
        null::text                                  as po_number,
        null::text                                  as sku,
        'missing_997_ack'                           as exception_class,
        0::numeric                                  as flag_dollars,
        null::integer                               as dispute_window_days,
        -- doc_date anchors DATE FILTERING only; dispute_window_days stays null,
        -- so expiry stays null and the class still carries no dispute clock.
        doc_date                                    as dispute_date_anchor,
        null::text                                  as invoice_number,
        'missing_997_ack'                           as match_status,
        true                                        as dollars_counted
    from match_997
    where ack_missing_or_late
),

-- ---------------------------------------------------------------------------
-- Union all exception classes and add dispute window expiry
-- ---------------------------------------------------------------------------
all_exceptions as (
    select * from ordered_not_asnd
    union all
    select * from shipped_not_invoiced
    union all
    select * from short_pay
    union all
    select * from uom_mismatch
    union all
    select * from qty_mismatch
    union all
    select * from exc_852
    union all
    select * from exc_997
)

select
    partner_id,
    exception_class,
    po_number,
    sku,
    invoice_number,
    case when dollars_counted then flag_dollars else 0 end as dollar_impact,
    flag_dollars,
    dollars_counted,
    dispute_window_days,
    dispute_date_anchor,
    -- expiry = dispute_date_anchor + window; null when no anchor or no window
    case
        when dispute_date_anchor is not null and dispute_window_days is not null
            then dispute_date_anchor + dispute_window_days * interval '1 day'
        else null
    end::date                                   as dispute_window_expires_at,
    -- urgency: expiry within 7 days
    case
        when dispute_date_anchor is not null
         and dispute_window_days is not null
         and (dispute_date_anchor + dispute_window_days * interval '1 day')::date
             <= current_date + 7
            then true
        else false
    end                                         as dispute_urgent,
    match_status,
    current_timestamp                           as mart_updated_at
from all_exceptions
