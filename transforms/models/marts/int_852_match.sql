{{
  config(materialized='view')
}}

-- 852 sell-through reconciliation: compares total distributor-reported
-- sell-through (852 product activity) against total shipped (856 ASN)
-- per partner and SKU.
--
-- Grain: one row per (partner_id, sku).
-- delta_qty = total_reported − total_shipped
-- Positive delta: distributor reports more sold than shipped.
-- Negative delta: distributor reports fewer sold than shipped.
--
-- Window and threshold (ruling 2026-12-04, stated on /catalog before any
-- count was seen): the window is the whole corpus, longer than the
-- distributors' 4-6 week ordering cycle. An item is flagged only when
-- |delta| exceeds tolerance_852_pct (default 5%) of lifetime shipped
-- (the distributor's purchases). Until then any nonzero delta flagged,
-- so all 100 items did. Sell-through with nothing shipped always flags.
--
-- Explained and unexplained (ruling 2026-12-05, stated on /catalog first):
-- explained_qty = units on order lines this tool already reports as having
-- no ASN (ordered_not_asnd: a removed ASN or mapping drift). The distributor
-- received and sold them, but no ASN counts them as shipped. unexplained_qty
-- = delta_qty - explained_qty. An item is flagged only when the unexplained
-- part exceeds tolerance_852_pct of purchases (ASN-shipped plus explained).
--
-- Units (2026-12-06): 852 sell-through is in eaches; 856 and 850 quantities
-- are in cases. Every quantity is converted to eaches with the SKU's case
-- pack before it is compared.

with

activity as (
    select
        partner_id,
        sku,
        sum(a.quantity * case when a.unit_of_measure = 'CA' then coalesce(cp.case_pack, 12) else 1 end)
            as total_reported_qty
    from {{ ref('stg_852_activity') }} a
    left join {{ ref('sku_case_packs') }} cp using (sku)
    group by 1, 2
),

shipped as (
    select
        partner_id,
        sku,
        sum(s.quantity * case when s.unit_of_measure = 'CA' then coalesce(cp.case_pack, 12) else 1 end)
            as total_shipped_qty
    from {{ ref('stg_856_asns') }} s
    left join {{ ref('sku_case_packs') }} cp using (sku)
    group by 1, 2
),

explained as (
    select
        partner_id,
        sku,
        sum(f.ordered_qty * case when f.po_uom = 'CA' then coalesce(cp.case_pack, 12) else 1 end)
            as explained_qty
    from {{ ref('int_four_way_match') }} f
    left join {{ ref('sku_case_packs') }} cp using (sku)
    where f.match_status = 'ordered_not_asnd'
    group by 1, 2
)

select
    act.partner_id,
    act.sku,
    act.total_reported_qty,
    coalesce(shp.total_shipped_qty, 0)                          as total_shipped_qty,
    act.total_reported_qty - coalesce(shp.total_shipped_qty, 0) as delta_qty,
    coalesce(exp.explained_qty, 0)                              as explained_qty,
    act.total_reported_qty - coalesce(shp.total_shipped_qty, 0)
        - coalesce(exp.explained_qty, 0)                        as unexplained_qty,
    abs(act.total_reported_qty - coalesce(shp.total_shipped_qty, 0) - coalesce(exp.explained_qty, 0))
        > {{ var('tolerance_852_pct', 0.05) }}
          * (coalesce(shp.total_shipped_qty, 0) + coalesce(exp.explained_qty, 0)) as has_discrepancy
from activity act
left join shipped shp
    on  act.partner_id = shp.partner_id
    and act.sku        = shp.sku
left join explained exp
    on  act.partner_id = exp.partner_id
    and act.sku        = exp.sku
