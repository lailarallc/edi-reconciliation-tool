{{
  config(materialized='table')
}}

-- Four-way match: 850 PO lines → 856 ASN items → 810 invoice lines → 820 payments.
--
-- UoM normalization: quantities are converted to the PO's UoM before
-- comparison, using each SKU's case pack from the sku_case_packs seed
-- (EA -> CA divides by the case pack, CA -> EA multiplies). Walmart 810
-- invoices in eaches (EA) while 850 orders in cases (CA). Until 2026-12-04 a
-- flat 12 per case was used for every SKU; the 15 SKUs that pack 24 or 6 then
-- normalized to 2x or 0.5x their cases and surfaced as false shipped_not_invoiced
-- rows. A SKU missing from the seed falls back to 12, the generator's default.
--
-- Tolerance thresholds are dbt variables so they can be overridden per engagement:
--   tolerance_qty_cases  (default: 0 cases since 2026-12-06; documents carry
--                         whole cases, so a line matches exactly or is flagged)
--   tolerance_dollar     (default: $5.00)
--
-- match_status values:
--   matched             — all four legs present within tolerance
--   ordered_not_asnd    — PO line has no matching ASN item
--   asnd_not_invoiced   — ASN present but no invoice for this PO/SKU
--   shipped_not_invoiced— shipped qty > invoiced qty beyond tolerance
--   invoiced_not_paid   — invoice present but no remittance payment
--   short_pay           — paid_amount < invoice_amount beyond tolerance (main status
--                         only when nothing earlier fails; see is_short_pay)
--   uom_mismatch        — ordered vs shipped (856 leg) or ordered vs invoiced
--                         (810 leg) outside tolerance, where that document's
--                         UoM differs from the PO's. uom_leg says which.
--   qty_mismatch        — ordered vs shipped outside tolerance (no UoM explanation)

{% set qty_tol    = var('tolerance_qty_cases', 0) %}
{% set dollar_tol = var('tolerance_dollar', 5)    %}

with

po as (
    select * from {{ ref('stg_850_pos') }}
),

-- aggregate ASN quantity per (partner_id, po_number, sku)
asn_agg as (
    select
        partner_id,
        po_number,
        sku,
        sum(quantity)        as shipped_qty,
        max(unit_of_measure) as shipped_uom,
        max(ship_date)       as asn_date
    from {{ ref('stg_856_asns') }}
    group by 1, 2, 3
),

-- invoices a credit memo cancels
credited as (
    select distinct partner_id, original_invoice_number as invoice_number
    from {{ ref('stg_810_invoices') }}
    where is_credit and original_invoice_number is not null
),

-- aggregate invoice quantity per (partner_id, po_number, sku), net of credit
-- memos (ruling 2026-12-05): an original, its credit and a rebill count once.
-- Until then credits were dropped and original + rebill counted twice.
invoice_agg as (
    select
        i.partner_id,
        i.po_number,
        i.sku,
        sum(case when i.is_credit then -i.quantity else i.quantity end) as invoiced_qty,
        max(i.unit_of_measure) filter (where not i.is_credit)          as invoiced_uom,
        -- the invoice still standing: not a credit, and not cancelled by one
        max(i.invoice_number) filter (where not i.is_credit and c.invoice_number is null) as invoice_number,
        -- invoice_amount is per-document; use max (same value repeated per line)
        max(i.invoice_amount) filter (where not i.is_credit and c.invoice_number is null) as invoice_amount
    from {{ ref('stg_810_invoices') }} i
    left join credited c
        on  c.partner_id     = i.partner_id
        and c.invoice_number = i.invoice_number
    group by 1, 2, 3
    having bool_or(not i.is_credit)
),

-- aggregate payments per (partner_id, invoice_number)
payment_agg as (
    select
        partner_id,
        rmr_invoice_number     as invoice_number,
        sum(rmr_amount)        as paid_amount
    from {{ ref('stg_820_remittances') }}
    group by 1, 2
),

-- join all four legs (left from PO outward)
joined as (
    select
        po.partner_id,
        po.po_number,
        po.line_number,
        po.sku,
        po.unit_of_measure                          as po_uom,
        po.quantity                                 as ordered_qty,
        po.unit_price,
        po.po_date,

        asn.shipped_qty,
        asn.shipped_uom,
        asn.asn_date,
        -- normalize shipped qty to PO UoM
        case
            when asn.shipped_qty is null
                then 0::numeric
            when asn.shipped_uom = po.unit_of_measure or asn.shipped_uom is null
                then asn.shipped_qty
            when asn.shipped_uom = 'EA' and po.unit_of_measure = 'CA'
                then asn.shipped_qty / coalesce(cp.case_pack, 12)
            when asn.shipped_uom = 'CA' and po.unit_of_measure = 'EA'
                then asn.shipped_qty * coalesce(cp.case_pack, 12)
            else asn.shipped_qty
        end                                         as shipped_qty_normalized,

        inv.invoiced_qty,
        inv.invoiced_uom,
        -- normalize invoiced qty to PO UoM
        case
            when inv.invoiced_qty is null
                then 0::numeric
            when inv.invoiced_uom = po.unit_of_measure or inv.invoiced_uom is null
                then inv.invoiced_qty
            when inv.invoiced_uom = 'EA' and po.unit_of_measure = 'CA'
                then inv.invoiced_qty / coalesce(cp.case_pack, 12)
            when inv.invoiced_uom = 'CA' and po.unit_of_measure = 'EA'
                then inv.invoiced_qty * coalesce(cp.case_pack, 12)
            else inv.invoiced_qty
        end                                         as invoiced_qty_normalized,

        inv.invoice_number,
        inv.invoice_amount,
        pay.paid_amount,

        asn.shipped_qty    is not null              as has_asn,
        inv.invoiced_qty   is not null              as has_invoice,
        pay.paid_amount    is not null              as has_payment

    from po
    left join {{ ref('sku_case_packs') }} cp
        on  cp.sku = po.sku
    left join asn_agg     asn
        on  po.partner_id = asn.partner_id
        and po.po_number  = asn.po_number
        and po.sku        = asn.sku
    left join invoice_agg inv
        on  po.partner_id = inv.partner_id
        and po.po_number  = inv.po_number
        and po.sku        = inv.sku
    left join payment_agg pay
        on  inv.partner_id     = pay.partner_id
        and inv.invoice_number = pay.invoice_number
),

final as (
    select
        *,
        -- deltas (post-normalization)
        ordered_qty       - shipped_qty_normalized              as ordered_vs_shipped_delta,
        shipped_qty_normalized - invoiced_qty_normalized        as shipped_vs_invoiced_delta,
        ordered_qty       - invoiced_qty_normalized             as ordered_vs_invoiced_delta,
        coalesce(invoice_amount, 0) - coalesce(paid_amount, 0) as invoice_vs_paid_delta,

        case
            when not has_asn
                then 'ordered_not_asnd'
            when not has_invoice
                then 'asnd_not_invoiced'
            -- NULL shipped_uom → treat as same as PO UoM (vendor omitted the field).
            -- Normalization already applies no conversion for NULL (see asn_agg above).
            -- The explicit `is not null` guard makes this consistent and readable.
            when abs(ordered_qty - shipped_qty_normalized) > {{ qty_tol }}
                 and shipped_uom is not null
                 and shipped_uom != po_uom
                then 'uom_mismatch'
            -- 810 leg, mirroring the 856 leg: the invoice is in a different UoM
            -- and, after conversion, disagrees with the order beyond tolerance.
            -- An error under one case (one each on a case of 12) passes silently.
            when abs(ordered_qty - invoiced_qty_normalized) > {{ qty_tol }}
                 and invoiced_uom is not null
                 and invoiced_uom != po_uom
                then 'uom_mismatch'
            when abs(ordered_qty - shipped_qty_normalized) > {{ qty_tol }}
                then 'qty_mismatch'
            when abs(shipped_qty_normalized - invoiced_qty_normalized) > {{ qty_tol }}
                then 'shipped_not_invoiced'
            when not has_payment
                then 'invoiced_not_paid'
            when abs(coalesce(invoice_amount, 0) - coalesce(paid_amount, 0)) > {{ dollar_tol }}
                then 'short_pay'
            else 'matched'
        end                                                      as match_status,

        -- More than one flag per line (2026-12-09): each check below is tested
        -- wherever the documents it compares exist, whatever match_status says.
        -- match_status above is unchanged and stays the line's main status.
        -- uom_leg is set wherever the UoM flag is; 856 named when both legs apply.
        case
            when has_asn
                 and abs(ordered_qty - shipped_qty_normalized) > {{ qty_tol }}
                 and shipped_uom is not null and shipped_uom != po_uom
                then '856'
            when has_invoice
                 and abs(ordered_qty - invoiced_qty_normalized) > {{ qty_tol }}
                 and invoiced_uom is not null and invoiced_uom != po_uom
                then '810'
        end                                                      as uom_leg,

        -- quantity mismatch: order vs ship notice, ship notice in the PO's UoM
        -- (an 856 in another UoM is the UoM flag's 856 leg instead)
        coalesce(has_asn
                 and abs(ordered_qty - shipped_qty_normalized) > {{ qty_tol }}
                 and not (shipped_uom is not null and shipped_uom != po_uom),
                 false)                                          as is_qty_mismatch,

        -- shipped vs. invoiced gap: both documents present
        coalesce(has_asn and has_invoice
                 and abs(shipped_qty_normalized - invoiced_qty_normalized) > {{ qty_tol }},
                 false)                                          as is_shipped_not_invoiced,

        -- Short pay as a second flag (owner ruling 2026-12-05): checked on every
        -- line with an invoice and a payment, whatever match_status says. The
        -- cascade above is unchanged, so every other class's count is unchanged;
        -- a short pay hidden behind an earlier status now still surfaces.
        coalesce(has_invoice and has_payment
                 and abs(coalesce(invoice_amount, 0) - coalesce(paid_amount, 0)) > {{ dollar_tol }},
                 false)                                          as is_short_pay

    from joined
),

flagged as (
    select
        *,
        uom_leg is not null                                      as is_uom_mismatch,
        -- the flag that carries the line's quantity dollars (once per line):
        -- the first that fires in cascade order. Equals match_status whenever
        -- match_status is one of these four classes.
        case
            when not has_asn            then 'ordered_not_asnd'
            when uom_leg is not null    then 'uom_mismatch'
            when is_qty_mismatch        then 'qty_mismatch'
            when is_shipped_not_invoiced then 'shipped_not_invoiced'
        end                                                      as first_flag
    from final
)

select * from flagged
