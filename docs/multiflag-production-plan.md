# Multi-flag rebuild: production plan (PR #4, branch `multiflag`)

Status: **written, not run.** Nothing in this file has touched production.
Owner ruling 2026-12-09: PR #4 is on HOLD. Every step below waits for Shawn's word.
Owner stops that apply: step P1 onward needs a database login and password
(stop 3); the swap is a production step and runs only after P1 reads back.

What changes on production: `edi_marts` only, by a schema swap. `edi_raw` is read,
never written. Nothing is dropped.

| Schema | Today | After the swap |
|---|---|---|
| `edi_marts` | live (built 2026-12-06 as `edi_marts_v3`) | the multi-flag build |
| `edi_marts_multiflag` | does not exist | gone (renamed to `edi_marts`) |
| `edi_marts_prev_20261209` | does not exist | today's live `edi_marts`, kept |
| `edi_raw` | live raw | unchanged |
| `edi_staging` and all other `_prev` schemas | stale (see P7) | unchanged |

## Connection (every production step)

Never use `localhost:5432`: it may be a standing proxy to production with a
machine-wide password. Use a fresh tunnel on 15432 and close it after.

```bash
# shell 1
flyctl proxy 15432:5432 -a cinderhaven-db
```

```bash
# shell 2: owner sets the login in this shell only; never echo it
export PGHOST=127.0.0.1 PGPORT=15432 PGDATABASE=cinderhaven
export PGUSER=<owner-supplied login>
read -rs PGPASSWORD && export PGPASSWORD
export PGBIN=/c/Users/mssha/tools/pg17/pgsql/bin     # pg_dump 17.7; production is PG17
export DBT="/c/Users/mssha/projects/active datasources/cinderhaven-data-platform/.venv/Scripts/dbt.exe"
export REPO=/c/Users/mssha/projects/published/edi-reconciliation-tool-multiflag
export BK=/c/Users/mssha/backups/edi-reconciliation-tool
```

dbt reads `POSTGRES_HOST/PORT/USER/PASSWORD/DB` (transforms/profiles.yml), so also:

```bash
export POSTGRES_HOST=$PGHOST POSTGRES_PORT=$PGPORT POSTGRES_USER=$PGUSER \
       POSTGRES_PASSWORD=$PGPASSWORD POSTGRES_DB=$PGDATABASE
```

## Row-count query (used in P1 and P3)

Exact counts for every table in the three backed-up schemas. Save as `$BK/rowcounts.sql`:

```sql
select table_schema, table_name,
       (xpath('/row/c/text()',
              query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name),
                           false, true, '')))[1]::text::bigint as n
from information_schema.tables
where table_schema in ('edi_marts', 'edi_raw', 'edi_staging') and table_type = 'BASE TABLE'
order by 1, 2;
```

## P1. Backup and read-back

1. Dump the affected schema (`edi_marts`), the schema it reads (`edi_raw`), and
   `edi_staging`. `edi_staging` is not changed by the swap, but
   `tests/test_matching.py` reads it by name (`stg_810_invoices`, `sku_case_packs`),
   so the step 4 rehearsal needs it in the restored copy, and the backup should
   hold everything the integration suite reads:

   ```bash
   "$PGBIN/pg_dump" -Fc -n edi_marts -n edi_raw -n edi_staging -f "$BK/edi_marts_raw_20261209.dump"
   "$PGBIN/psql" -X -A -F'|' -t -f "$BK/rowcounts.sql" > "$BK/rowcounts_prod_20261209.txt"
   ```

2. Read back, part 1: the archive lists every table.

   ```bash
   "$PGBIN/pg_restore" --list "$BK/edi_marts_raw_20261209.dump" | grep -c " TABLE DATA "
   ```

   Gate: equals the number of lines in `rowcounts_prod_20261209.txt`.

3. Read back, part 2: restore into a throwaway local cluster (not production,
   not port 5432) and compare counts table by table.

   ```bash
   SCR=/c/Users/mssha/AppData/Local/Temp/pgscratch_20261209
   "$PGBIN/initdb" -D "$SCR" -U postgres --auth=trust
   "$PGBIN/pg_ctl" -D "$SCR" -o "-p 55432" -l "$SCR/log.txt" start
   "$PGBIN/createdb" -h 127.0.0.1 -p 55432 -U postgres prodcheck_20261209
   "$PGBIN/pg_restore" -h 127.0.0.1 -p 55432 -U postgres -d prodcheck_20261209 \
       --no-owner --no-privileges --exit-on-error "$BK/edi_marts_raw_20261209.dump"
   "$PGBIN/psql" -h 127.0.0.1 -p 55432 -U postgres -d prodcheck_20261209 \
       -X -A -F'|' -t -f "$BK/rowcounts.sql" > "$BK/rowcounts_restore_20261209.txt"
   diff "$BK/rowcounts_prod_20261209.txt" "$BK/rowcounts_restore_20261209.txt" && echo READBACK PASSED
   ```

   Gate: `READBACK PASSED`. If it fails, stop: no production step runs without a
   verified backup.

4. Rehearse P2 to P5 on `prodcheck_20261209` (same commands, `POSTGRES_PORT=55432`,
   `POSTGRES_USER=postgres`, `POSTGRES_DB=prodcheck_20261209`), including the
   rollback SQL. Gate: every P3 figure matches, and the rollback returns 26,688 /
   $4,877,038. The integration suite (`tests/test_matching.py`) runs here, against
   the swapped copy: it reads `edi_marts` and `edi_staging` by name, so it cannot
   check `edi_marts_multiflag` on production before the swap (see P7).

## P2. Build into a new schema

From the branch head that was gated (record the SHA):

```bash
cd "$REPO/transforms"
git rev-parse HEAD
"$DBT" build --profiles-dir . --vars '{build_schema: edi_marts_multiflag}'
```

`build_schema` puts every node (staging views, the `sku_case_packs` seed,
`int_four_way_match`, `int_852_match`, `int_997_match`, `int_document_links`,
`fct_exceptions`, and the schema tests) into `edi_marts_multiflag`, and writes
nowhere else. `int_four_way_match` and `fct_exceptions` cannot be built alone into
a new schema: with `build_schema` their refs resolve inside that schema, so their
parents must be there too. The whole schema is what the swap moves.

Gate: 71 of 71 (70 before this branch, plus the `not_null` test on `dollars_counted`).

## P3. Gate

Run each query; every one must return the expected result.

1. Per class (expected from the read-only build reported in PR #4):

   ```sql
   select exception_class, count(*) as n, round(sum(dollar_impact)) as counted,
          round(sum(flag_dollars) filter (where not dollars_counted)) as not_counted
   from edi_marts_multiflag.fct_exceptions group by 1 order by 1;
   ```

   | Class | Rows | Dollars counted | Later-flag gap, not counted |
   |---|---:|---:|---:|
   | ordered_not_asnd | 9,362 | $3,476,611 | n/a |
   | qty_mismatch | 6,285 | $372,258 | $56,454 |
   | shipped_not_invoiced | 7,801 | $0 | $173,332 |
   | uom_mismatch | 3,033 | $9,669 | $2,447 |
   | short_pay | 4,966 | $538,566 | n/a |
   | 852_discrepancy | 25 | $479,933 | n/a |
   | missing_997_ack | 4,534 | $0 | n/a |

2. Totals: `select count(*), round(sum(dollar_impact)) from edi_marts_multiflag.fct_exceptions;`
   Expected **36,006** and **4877038**. Same query on live `edi_marts`: 26,688 and 4877038.

3. A line's dollars count once:

   ```sql
   select count(*) from (
     select partner_id, po_number, sku from edi_marts_multiflag.fct_exceptions
     where dollars_counted and exception_class in
           ('ordered_not_asnd','uom_mismatch','qty_mismatch','shipped_not_invoiced')
     group by 1, 2, 3 having count(*) > 1) t;
   ```

   Expected 0.

4. Detection unchanged: the cascade gives the same main status to every line.

   ```sql
   (select partner_id, po_number, sku, match_status from edi_marts_multiflag.int_four_way_match
    except all
    select partner_id, po_number, sku, match_status from edi_marts.int_four_way_match)
   union all
   (select partner_id, po_number, sku, match_status from edi_marts.int_four_way_match
    except all
    select partner_id, po_number, sku, match_status from edi_marts_multiflag.int_four_way_match);
   ```

   Expected 0 rows.

5. Rows that were exceptions before are unchanged, dollars included:

   ```sql
   with k as (select partner_id, exception_class, po_number, sku, invoice_number,
                     dollar_impact, dispute_window_days, dispute_date_anchor, match_status
              from edi_marts.fct_exceptions),
        n as (select partner_id, exception_class, po_number, sku, invoice_number,
                     dollar_impact, dispute_window_days, dispute_date_anchor, match_status
              from edi_marts_multiflag.fct_exceptions
              where exception_class in ('short_pay','852_discrepancy','missing_997_ack')
                 or exception_class = match_status)
   select (select count(*) from (select * from k except all select * from n) a) as lost,
          (select count(*) from (select * from n except all select * from k) b) as changed;
   ```

   Expected 0 and 0.

6. Recall, strict validator, against the production ledger archived 2026-12-06:

   ```bash
   cd "$REPO"
   python -m corpus.validate --ledger "$BK/prod_20261206/discrepancy_ledger.csv" \
       --schema edi_marts_multiflag --staging-schema edi_marts_multiflag --raw-schema edi_raw \
       | tee "$BK/recall_multiflag_20261209.txt"
   ```

   Expected: mapping-drift misses 3 (was 7); hidden shipped-not-invoiced 15 (was 861);
   hidden UoM 0 (was 612); every other class as in `prod_20261206/recall.txt`.
   Pass `--staging-schema` explicitly: the default `edi_staging` is stale (P7).

7. Free disk on the database volume: one more marts copy fits (the 12-06 marts
   copy was built with 1.78 GB free). Check `select pg_size_pretty(pg_database_size('cinderhaven'));`
   and the Fly volume before P2.

Any figure off: stop, report, drop nothing. `edi_marts_multiflag` stays for diagnosis.

## P4. Swap in one transaction

```sql
begin;
set local lock_timeout = '10s';
do $$ begin
  if to_regnamespace('edi_marts_multiflag') is null then raise exception 'edi_marts_multiflag missing'; end if;
  if to_regnamespace('edi_marts_prev_20261209') is not null then raise exception 'edi_marts_prev_20261209 exists'; end if;
end $$;
alter schema edi_marts rename to edi_marts_prev_20261209;
alter schema edi_marts_multiflag rename to edi_marts;
do $$ declare n bigint; d numeric; begin
  select count(*), round(sum(dollar_impact)) into n, d from edi_marts.fct_exceptions;
  if n <> 36006 or d <> 4877038 then raise exception 'swap check failed: % rows, % dollars', n, d; end if;
end $$;
commit;
```

Any error rolls the whole transaction back; the live site keeps today's marts.
Views move with their schema (Postgres binds them by object, not by name).

**Rollback SQL** (one transaction; returns today's live marts):

```sql
begin;
set local lock_timeout = '10s';
alter schema edi_marts rename to edi_marts_multiflag;
alter schema edi_marts_prev_20261209 rename to edi_marts;
do $$ declare n bigint; d numeric; begin
  select count(*), round(sum(dollar_impact)) into n, d from edi_marts.fct_exceptions;
  if n <> 26688 or d <> 4877038 then raise exception 'rollback check failed: % rows, % dollars', n, d; end if;
end $$;
commit;
```

Last resort, on Shawn's word: rename the broken `edi_marts` aside, then
`"$PGBIN/pg_restore" -n edi_marts --no-owner -d cinderhaven "$BK/edi_marts_raw_20261209.dump"`.

## P5. Merge PR #4 in the same window

The dashboard text on this branch describes multi-flag marts; the live text
describes one status per line. Merge straight after the swap so the two go live together.

```bash
gh pr merge 4 --repo lailarallc/edi-reconciliation-tool --merge
gh run watch --repo lailarallc/edi-reconciliation-tool \
  $(gh run list --repo lailarallc/edi-reconciliation-tool --workflow fly-deploy.yml -L 1 --json databaseId -q '.[0].databaseId')
```

The push to `main` runs **Deploy to Fly.io** (fly-deploy.yml). Check the live page
at 1280 px and 375 px: headline $4.4M; Shipped vs. Invoiced Gap card $0 / 7,801
with "Its dollars are counted under each line's first flag."; Quantity Mismatch
6,285; UoM 3,033; drill-downs return 200.

If the deploy fails: run the rollback SQL, then revert the merge commit
(`git revert -m 1 <merge sha>`, push to main) so text and data match again.

PR #3 (dashes) is held too. If it lands first, rebase `multiflag` on main and
re-run the unit suite before P5.

## P6. dbt-refresh workflow caveat

`.github/workflows/dbt-refresh.yml` rebuilds `edi_marts.fct_exceptions` on the live
database by itself. It compiles **without** `build_schema`, so its refs resolve by
default naming: `edi_marts.int_four_way_match`, `edi_marts.int_852_match`,
`edi_marts.int_997_match`, and `edi_staging.stg_810_invoices`,
`edi_staging.stg_820_remittances`, `edi_staging.sku_case_packs`.

- Before the swap: it fails, because live `edi_marts.int_four_way_match` has no
  `first_flag`, `is_uom_mismatch`, `is_qty_mismatch` or `is_shipped_not_invoiced`.
- After the swap: it runs, but reads the stale `edi_staging` (P7) for short pay's
  latest payment, the 852 average price and the case packs. It would silently
  rewrite the live mart from old raw data. Its own check only tests 997 anchors.
- It runs on `workflow_dispatch` or a push that changes the workflow file. PR #4
  does not touch it, so the merge does not trigger it.

Rule until it is fixed: do not dispatch dbt-refresh. Fixing it (pass
`--vars '{build_schema: edi_marts}'` or point it at a full build) is its own change.

## P7. Finding: stale `edi_staging` views

Not fixed here; for Shawn's ruling.

- The standalone `edi_staging` schema holds dbt's default-named staging views.
  Since 2026-12-05 every build went into a side schema with `build_schema`, so
  each live marts schema carries its own `stg_*` views and seed. `edi_staging` was
  not rebuilt.
- On 2026-12-06, P1 renamed `edi_raw` to `edi_raw_prev`. Postgres views bind by
  object, so `edi_staging.*` now read `edi_raw_prev` (the pre-rebuild raw data),
  not `edi_raw`. (Same mechanism GATE-UNITS.md records for the live views.)
- What reads `edi_staging` by name: `corpus/validate.py` (default
  `--staging-schema edi_staging`), `tests/test_matching.py` (`edi_staging.sku_case_packs`,
  `edi_staging.stg_810_invoices`), dbt-refresh (P6), and any plain `dbt run`.
- Read-only check before P2 (expected: the views depend on `edi_raw_prev`):

  ```sql
  select distinct v.relname as view, s.nspname || '.' || t.relname as reads
  from pg_depend d
  join pg_rewrite r on r.oid = d.objid
  join pg_class v on v.oid = r.ev_class
  join pg_namespace vn on vn.oid = v.relnamespace
  join pg_class t on t.oid = d.refobjid and t.oid <> v.oid
  join pg_namespace s on s.oid = t.relnamespace
  where vn.nspname = 'edi_staging' order by 1, 2;
  ```

- Options for the ruling: (a) rebuild `edi_staging` from `edi_raw` with a default
  dbt run of the staging models only; (b) rename it with a date and point every
  reader at the live marts schema; (c) leave it and keep passing
  `--staging-schema` explicitly. None is part of this rebuild.

## Not in this plan

Dropping any `_prev`, `_strict` or `edi_staging` schema. The blog post's figures.
The 852 or 997 checks (unchanged by this branch).
