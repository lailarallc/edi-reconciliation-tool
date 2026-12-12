-- Gate for the edi_staging rebuild: edi_staging_new must equal, row for row,
-- the staging views and seed inside the live edi_marts (built 2026-12-12 with
-- build_schema, so its own stg_* views read the current edi_raw), and must read
-- only edi_raw. Read-only. Fails with an exception on the first difference.
\set ON_ERROR_STOP on
do $$
declare
  rel text;
  n_new bigint; n_live bigint; d1 bigint; d2 bigint;
  stale text;
begin
  foreach rel in array array['stg_850_pos', 'stg_856_asns', 'stg_810_invoices', 'stg_820_remittances',
                             'stg_852_activity', 'stg_997_acks', 'sku_case_packs'] loop
    if to_regclass('edi_staging_new.' || rel) is null then
      raise exception 'GATE FAILED: edi_staging_new.% missing', rel;
    end if;
    execute format('select count(*) from edi_staging_new.%I', rel) into n_new;
    execute format('select count(*) from edi_marts.%I', rel) into n_live;
    execute format('select count(*) from (select * from edi_staging_new.%1$I except all select * from edi_marts.%1$I) x', rel) into d1;
    execute format('select count(*) from (select * from edi_marts.%1$I except all select * from edi_staging_new.%1$I) x', rel) into d2;
    raise notice 'GATE %: new % rows, live % rows, new-not-live %, live-not-new %', rel, n_new, n_live, d1, d2;
    if n_new <> n_live or d1 <> 0 or d2 <> 0 then
      raise exception 'GATE FAILED: edi_staging_new.% differs from edi_marts.%', rel, rel;
    end if;
  end loop;

  select string_agg(distinct v.relname || ' reads ' || s.nspname || '.' || t.relname, '; ') into stale
  from pg_depend d
  join pg_rewrite r on r.oid = d.objid
  join pg_class v on v.oid = r.ev_class
  join pg_namespace vn on vn.oid = v.relnamespace
  join pg_class t on t.oid = d.refobjid and t.oid <> v.oid
  join pg_namespace s on s.oid = t.relnamespace
  where vn.nspname = 'edi_staging_new'
    and s.nspname not in ('edi_raw', 'edi_staging_new', 'pg_catalog');
  if stale is not null then
    raise exception 'GATE FAILED: edi_staging_new reads %', stale;
  end if;
  raise notice 'GATE PASSED: edi_staging_new equals the live marts staging and reads only edi_raw';
end $$;
