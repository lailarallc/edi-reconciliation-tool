# edi_staging rebuild (2026-12-12)

Status: **run on production 2026-12-12.** Closes multiflag plan P7.

## Problem

`edi_staging` holds dbt's default-named staging views. Since 2026-12-05 every
build went into a side schema with `build_schema`, so `edi_staging` was never
rebuilt. Postgres views bind by object, so when `edi_raw` was renamed aside on
2026-12-05 every `edi_staging` view kept reading `edi_raw_prev_20261205`.
`edi_staging` also had no `sku_case_packs` (the seed that replaced
`uom_conversions` on 2026-12-04).

Readers by name: `tests/test_matching.py` (4 tests failed), `corpus/validate.py`
(default `--staging-schema`), the Makefile `validate` target, and dbt-refresh
(now guarded by `scripts/check_staging_current.sql`).

## Fix

Build the staging models and seed into a side schema, gate them, swap in one
transaction. Nothing is dropped. The old schema is kept as
`edi_staging_prev_20261212`; the views of `edi_marts_prev_20261205` that read it
keep reading it.

```bash
# tunnel on 15432 (never 5432); login from env, never printed
cd transforms
dbt build --profiles-dir . --select path:models/staging sku_case_packs \
  --vars '{build_schema: edi_staging_new}'          # 43/43
cd ..
psql -X -f scripts/staging_rebuild/gate.sql          # row-for-row vs edi_marts' own staging
psql -X -f scripts/staging_rebuild/swap.sql          # renames + staging guard, one transaction
# undo: psql -X -f scripts/staging_rebuild/rollback.sql
```

`gate.sql` compares each of the 6 `stg_*` views and `sku_case_packs` with the
copies inside the live `edi_marts` (built 2026-12-12 with `build_schema`, so
they read the current `edi_raw`): row counts and `except all` both ways must
match, and `edi_staging_new` may read only `edi_raw`. `swap.sql` runs the
staging guard before `COMMIT`; a guard failure stops psql and the open
transaction rolls back (rehearsed: the old `edi_staging` stayed live).

## Run (2026-12-12)

- Backup `edi_prestaging_20261212.dump` (edi_marts, edi_raw, edi_staging,
  edi_raw_prev_20261205), restored to a local UTF8 copy: 16/16 tables match.
- Rehearsal on that copy: build 43/43, gate passed, swap / rollback / swap, a
  forced guard failure rolled back, main's integration suite 46/46.
- Production: build 43/43; gate identical to the rehearsal (stg_850_pos 77,480;
  stg_856_asns 69,649; stg_810_invoices 77,664; stg_820_remittances 17,032;
  stg_852_activity 36,619; stg_997_acks 27,993; sku_case_packs 50; 0 differences);
  swap committed; guard passes. Live marts unchanged: 36,006 exceptions, $4,877,038.19.
- Post-fix dump `edi_poststaging_20261212.dump` restored locally (17/17 tables):
  main's integration suite 46 passed, including the 4 that failed before.
