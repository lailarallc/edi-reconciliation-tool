-- Swap the rebuilt staging in, in one transaction. The old edi_staging is kept
-- as edi_staging_prev_20261212 (nothing dropped; views that read it, such as
-- edi_marts_prev_20261205.*, keep reading it). The staging guard runs inside
-- the transaction: if it fails, psql stops before COMMIT and the connection's
-- open transaction rolls back.
-- Run from the repo root: psql -X -v ON_ERROR_STOP=1 -f scripts/staging_rebuild/swap.sql
\set ON_ERROR_STOP on
begin;
set local lock_timeout = '10s';
do $$ begin
  if to_regnamespace('edi_staging_new') is null then raise exception 'edi_staging_new missing'; end if;
  if to_regnamespace('edi_staging_prev_20261212') is not null then raise exception 'edi_staging_prev_20261212 exists'; end if;
end $$;
alter schema edi_staging rename to edi_staging_prev_20261212;
alter schema edi_staging_new rename to edi_staging;
\ir ../check_staging_current.sql
commit;
select 'STAGING SWAP COMMITTED';
