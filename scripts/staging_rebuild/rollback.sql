-- Undo swap.sql in one transaction: the old edi_staging returns, the rebuilt
-- one goes back to edi_staging_new.
\set ON_ERROR_STOP on
begin;
set local lock_timeout = '10s';
alter schema edi_staging rename to edi_staging_new;
alter schema edi_staging_prev_20261212 rename to edi_staging;
do $$ begin
  if to_regclass('edi_staging.uom_conversions') is null then raise exception 'rollback check failed: old edi_staging not back'; end if;
end $$;
commit;
select 'STAGING ROLLBACK COMMITTED';
