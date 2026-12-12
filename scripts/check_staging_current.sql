-- Fails unless edi_staging reads current raw data (run before any refresh that
-- compiles with default schema names, e.g. .github/workflows/dbt-refresh.yml).
--
-- Why: Postgres views bind to tables by object, not by name. When edi_raw was
-- renamed aside on 2026-12-05, every edi_staging view kept reading the renamed
-- schema (edi_raw_prev_20261205), so a default-named rebuild would silently
-- rewrite the live mart from old raw data (multiflag plan P6/P7).
--
-- Checks, read-only:
--   1. every staging relation the dbt models read exists in edi_staging;
--   2. every edi_staging view reads only edi_raw (or edi_staging itself);
--   3. edi_staging.sku_case_packs holds the same rows as edi_marts.sku_case_packs.
-- Usage: psql -v ON_ERROR_STOP=1 -f scripts/check_staging_current.sql
\set ON_ERROR_STOP on
do $$
declare
  missing text;
  stale   text;
  seed_diff bigint;
begin
  select string_agg(r, ', ' order by r) into missing
  from unnest(array['stg_850_pos', 'stg_856_asns', 'stg_810_invoices', 'stg_820_remittances',
                    'stg_852_activity', 'stg_997_acks', 'sku_case_packs']) as r
  where to_regclass('edi_staging.' || r) is null;
  if missing is not null then
    raise exception 'STAGING GUARD FAILED: edi_staging is missing %', missing;
  end if;

  select string_agg(distinct v.relname || ' reads ' || s.nspname || '.' || t.relname, '; ') into stale
  from pg_depend d
  join pg_rewrite r on r.oid = d.objid
  join pg_class v on v.oid = r.ev_class
  join pg_namespace vn on vn.oid = v.relnamespace
  join pg_class t on t.oid = d.refobjid and t.oid <> v.oid
  join pg_namespace s on s.oid = t.relnamespace
  where vn.nspname = 'edi_staging'
    and s.nspname not in ('edi_raw', 'edi_staging', 'pg_catalog');
  if stale is not null then
    raise exception 'STAGING GUARD FAILED: edi_staging does not read current raw data: %', stale;
  end if;

  select count(*) into seed_diff from (
    (select sku, case_pack from edi_staging.sku_case_packs
     except all select sku, case_pack from edi_marts.sku_case_packs)
    union all
    (select sku, case_pack from edi_marts.sku_case_packs
     except all select sku, case_pack from edi_staging.sku_case_packs)) x;
  if seed_diff <> 0 then
    raise exception 'STAGING GUARD FAILED: edi_staging.sku_case_packs differs from edi_marts.sku_case_packs (% rows)', seed_diff;
  end if;

  raise notice 'STAGING GUARD PASSED: edi_staging reads edi_raw; seed matches edi_marts';
end $$;
