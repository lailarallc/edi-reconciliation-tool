# edi-reconciliation-tool — Failure Log

What was attempted that didn't work, why it didn't work, and what was
tried next.

Lower bar than DECISIONS.md — capture failures even when they didn't
produce a durable rule. The whole point: future-you (or future-Claude)
shouldn't re-attempt dead ends because the lesson got lost.

---

## Format

### YYYY-MM-DD — [One-line failure description]

**Attempted:** [What was tried]

**Why it didn't work:** [Concrete reason, not "it broke." If the
failure mode was technical, name the specific issue. If the failure
mode was scope or approach, name that.]

**What we tried instead:** [The next attempt, which may also have
failed and may have its own entry below]

**Status:** Resolved / open / abandoned

**Tags:** [keywords for future text-search — e.g., "rendering, pandoc,
quarto" or "scope, scrollytelling, decoration"]

---

## Entries

### 2026-06-10 — Eager imports in corpus/generator/__init__.py caused RuntimeWarning on `-m` run

**Attempted:** `corpus/generator/__init__.py` imported `CanonicalOrder`, `CorpusError`, etc. directly from `corpus.generator.base` at module level so callers could do `from corpus.generator import CanonicalOrder`.

**Why it didn't work:** When running `python -m corpus.generator.base`, Python first imports the parent package (`corpus.generator.__init__`), which imports `corpus.generator.base`. Then Python tries to set `corpus.generator.base` as `__main__`, but the module is already in `sys.modules` under its package path, not as `__main__`. Python 3.12+ emits: `RuntimeWarning: 'corpus.generator.base' found in sys.modules after import of package 'corpus.generator', but prior to execution of 'corpus.generator.base'; this may result in unpredictable behaviour`.

**What we tried instead:** Moved all imports from submodules to `TYPE_CHECKING` blocks in `__init__.py`. The Protocol and GenerateResult are defined inline; callers import from the submodules directly (`from corpus.generator.base import ...`). No warning.

**Status:** Resolved

**Tags:** python, packaging, module, __main__, TYPE_CHECKING, RuntimeWarning

---

### 2026-06-13 — PowerShell env var syntax silently fails in the Bash tool, causing all tests to skip

**Attempted:** Setting `DATABASE_URL` for pytest using PowerShell syntax inside the Bash tool: `$env:DATABASE_URL="postgresql://..." python -m pytest ...`

**Why it didn't work:** The Bash tool runs bash (POSIX shell), not PowerShell. The `$env:` prefix is PowerShell-specific; bash interprets it as a failed variable expansion and the env var is never set. The test suite treats a missing `DATABASE_URL` as "no DB available" and skips all 28 tests silently — no error, just `28 skipped in 0.06s`. Easy to misread as a successful (empty) run.

**What we tried instead:** Used bash inline env var syntax: `DATABASE_URL="postgresql://..." python -m pytest ...`. All 28 tests ran.

**Status:** Resolved

**Tags:** bash, powershell, env-var, pytest, skip, DATABASE_URL, integration-tests

---

### 2026-06-11 — `fly postgres attach` fails with superuser auth error on managed clusters

**Attempted:** Running `fly postgres attach cinderhaven-db --app edi-reconciliation-tool` to wire DATABASE_URL automatically.

**Why it didn't work:** The Fly CLI's attach command authenticates as the `postgres` superuser using an internal mechanism that expects the cluster's superuser password. On cinderhaven-db, that superuser password differs from the app-user credentials. Error: `500: failed SASL auth (FATAL: password authentication failed for user "postgres")`.

**What we tried instead:** Constructed DATABASE_URL manually using the Fly internal (flycast) hostname and the known `postgres` credentials from the local `.env`. Set with `fly secrets set DATABASE_URL="postgresql://postgres:<password>@cinderhaven-db.flycast:5432/cinderhaven"`. The flycast hostname (`<app>.flycast`) is only reachable within the same Fly organization's private network — correct for app-to-db communication.

**Status:** Resolved

**Tags:** fly.io, postgres, fly-postgres-attach, flycast, secrets, authentication, deploy

---

### 2026-06-10 — Starlette 1.0.x TemplateResponse API break causes silent Jinja2 LRU TypeError

**Attempted:** Calling `templates.TemplateResponse("template.html", {"request": request, ...})` — the pre-1.0 Starlette API where `name` is the first positional arg and context is a dict containing `request`.

**Why it didn't work:** Starlette 1.0.0 changed `TemplateResponse` to take `request` as the first positional argument. When called with the old signature, Starlette passes the context dict as the template `name` to Jinja2. Jinja2's LRU cache then tries to use the dict as a hash key, raising `TypeError: unhashable type: 'dict'`. The app starts cleanly — the error only surfaces at request time, making it easy to miss in pre-deploy checks.

**What we tried instead:** Updated all `TemplateResponse` calls to the new signature: `templates.TemplateResponse(request, "template.html", {...})` with `request` removed from the context dict. Starlette 1.0+ still makes `request` available inside templates automatically. All 4 failing route tests resolved immediately.

**Status:** Resolved

**Tags:** starlette, jinja2, fastapi, templating, api-break, upgrade, lru-cache, TypeError

---

### 2026-06-16 — PowerShell splits `fly ssh console -C` arguments at internal quotes

**Attempted:** Running `fly ssh console -C "python -c '...'"` via the PowerShell tool to query the Fly.io database.

**Why it didn't work:** PowerShell re-parses the `-C` argument at internal quote boundaries, splitting a single string into multiple arguments. `fly ssh console` then errors with "accepts at most 1 arg(s)". This is a PowerShell-specific quoting issue — bash passes the entire string as one argument.

**What we tried instead:** Switched to the Bash tool for all `fly ssh console` commands. Bash handles the nested quoting correctly.

**Status:** Resolved

**Tags:** fly.io, ssh, powershell, quoting, bash, windows

---

### 2026-06-16 — fly ssh console fails when app VMs are stopped (auto-start)

**Attempted:** Running `fly ssh console -a edi-reconciliation-tool -C "python -c ..."` to query the database from the app container.

**Why it didn't work:** App machines were in stopped state (Fly auto-start/auto-stop). `fly ssh console` requires a running VM to connect to. Error: "app edi-reconciliation-tool has no started VMs."

**What we tried instead:** Used `fly proxy 5433:5432 -a cinderhaven-db` to tunnel directly to the Postgres cluster, then ran diagnostic queries locally via psycopg2. This bypasses the app entirely and works regardless of app machine state.

**Status:** Resolved

**Tags:** fly.io, ssh, proxy, auto-start, database, debugging

---

### 2026-07-20 — `dbt` command not on PATH in PowerShell; `python -m dbt` also fails

**Attempted:** Running `dbt run --select fct_exceptions` via PowerShell to rebuild the fct_exceptions model.

**Why it didn't work:** `dbt` is installed under the Windows Store Python user-local scripts dir (`C:\Users\mssha\AppData\Local\Packages\PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0\LocalCache\local-packages\Python313\Scripts\dbt.exe`) which is not on the PowerShell PATH. Trying `python -m dbt` also fails with "No module named dbt.__main__" — dbt doesn't support `-m` invocation.

**What we tried instead:** Used the full path to the dbt exe directly. Worked immediately.

**Status:** Resolved

**Tags:** dbt, PATH, windows, powershell, python, pip, user-local

---

### 2026-07-20 — POSTGRES_PASSWORD in cinderhaven-data-platform .env was stale; SU_PASSWORD is the live credential

**Attempted:** Used POSTGRES_PASSWORD from cinderhaven-data-platform/.env to authenticate to cinderhaven-db as the postgres role.

**Why it didn't work:** The POSTGRES_PASSWORD env var in the "source of truth" repo had drifted from the actual live password for the postgres role. The live password matched SU_PASSWORD (a separate var in the same file used by Fly to set the superuser password). When Fly rotates or resets the password, it updates SU_PASSWORD but POSTGRES_PASSWORD can drift if not manually synced.

**What we tried instead:** Tested SU_PASSWORD via SSH, confirmed it authenticates. Updated POSTGRES_PASSWORD, OPERATOR_PASSWORD, and DATABASE_URL in the platform .env, then propagated to all 11 local .env files and 4 Fly app secrets.

**Status:** Resolved

**Tags:** credentials, postgres, SU_PASSWORD, desync, fly.io, cinderhaven-db, env

---

### 2026-06-16 — Assumed lifecycle PAID > INVOICED was caused by duplicate data loads; actual cause was 820 RMR grain

**Attempted:** Hypothesized that the PAID inflation was from running the corpus loader multiple times without truncating, resulting in duplicate raw rows.

**Why it didn't work:** Raw table row counts were reasonable (86K rows, avg 101 qty/line = 8.7M cases). The data was not duplicated. The actual cause was the 820 corpus generator emitting one RMR segment per PO line item instead of one per invoice. The `payment_agg` CTE in `int_four_way_match.sql` sums all RMR amounts per invoice, so 18 line-item RMRs inflated the total 18x.

**What we tried instead:** Progressive database investigation — checked raw counts (fine), mart totals (fine), dollar totals (PAID 2.5x INVOICED), then drilled into per-invoice RMR rows to find the grain mismatch. Added a server-side cap and client-side guard while documenting the generator bug for a future fix.

**Status:** Resolved (mitigated; upstream generator fix tracked in docs/finding-820-rmr-grain.md)

**Tags:** 820, RMR, grain, lifecycle, debugging, hypothesis, corpus-generator, int_four_way_match

---

### 2026-12-04 — Could not reach production Postgres to measure or test the figure fixes

**Attempted:** Open `flyctl proxy` to cinderhaven-db and run read-only queries with the machine POSTGRES_PASSWORD to count int_997_match rows, 852 deltas and UoM rows.

**Why it didn't work:** The session's auto-mode permission classifier refused the tunnel (unauthorized access to production). No local Postgres exists and Docker is broken, and the corpus generator reads canonical orders from that same DB, so there was no offline route to the numbers.

**What we tried instead:** Read the live pages as text with curl for the old figures; reasoned from generator and model code; shipped only changes provable with mocked-DB unit tests; wrote the 997 integration tests unrun.

**Status:** Resolved 2026-12-06 — the owner approved production steps; `flyctl proxy` with the existing .env login worked.

**Tags:** production, fly proxy, permissions, auto-mode, integration tests, recall validation, 997, 852

---

### 2026-12-06 — Raw-table hashes differed between local rehearsal and production

**Attempted:** Prove P2 regenerated raw tables match the rehearsal by md5 of `string_agg(t::text order by t::text)` on each server.

**Why it didn't work:** 5 of 6 tables differed. Local pg17 runs in America/New_York, production in UTC, so timestamptz columns render differently as text; sort collation also differs between servers.

**What we tried instead:** `set timezone='UTC'` and `order by t::text collate "C"` on both sides. All 6 tables identical.

**Status:** Resolved

**Tags:** hash, timezone, collation, rehearsal, production, gate, postgres

---

### 2026-12-12 — Backup of edi_marts/edi_raw/edi_staging would not restore

**Attempted:** P1 of the multi-flag plan: `pg_dump -Fc -n edi_marts -n edi_raw -n edi_staging`, then `pg_restore --exit-on-error` into a scratch cluster.

**Why it didn't work:** The `edi_staging` views read `edi_raw_prev_20261205` (views bind by object, and that schema was renamed on 2026-12-05). The schema was not in the dump, so creating `stg_852_activity` failed and the restore stopped.

**What we tried instead:** Listed cross-schema view dependencies from `pg_depend`/`pg_rewrite`. Re-dumped with `-n edi_raw_prev_20261205` added; 16/16 tables and every total read back.

**Status:** Resolved

**Tags:** backup, pg_dump, pg_restore, views, edi_staging, stale schema, read-back

---

### 2026-12-12 — dbt build failed on the scratch copy (database name and encoding)

**Attempted:** Rehearse the multi-flag build on a restored copy named `prodcheck_20261212` in a fresh local PG17 cluster.

**Why it didn't work:** (1) dbt sources name the database `cinderhaven`, so the database name must match: "cross-database references are not implemented". (2) `initdb` on Windows defaults to WIN1252, so psycopg2 could not send the `→` in SQL comments ("'charmap' codec can't encode"). `PYTHONUTF8=1` did not help; the server encoding is what matters.

**What we tried instead:** `createdb -E UTF8 -T template0 --locale=C cinderhaven` on the scratch cluster, then re-restored. Build 71/71.

**Status:** Resolved

**Tags:** dbt, rehearsal, scratch cluster, encoding, utf8, windows, database name

---

### 2026-12-12 — `git checkout --ours` on a merge conflict dropped the other side's edits

**Attempted:** Resolve the cascade-footnote conflict (merging main/PR #3 into multiflag) by `git checkout --ours` on catalog.html and dashboard.html.

**Why it didn't work:** `--ours` takes the whole file, not just the conflicted hunk, so PR #3's other dash fixes in those two files were lost (12 added lines with dashes vs main).

**What we tried instead:** `git checkout -m` to recreate the conflicts, then kept our side only inside the conflict markers. A check showed 0 added lines with dashes.

**Status:** Resolved

**Tags:** git, merge conflict, checkout --ours, dashes

---

### 2026-12-16 — CI test gate for fly-deploy dropped: the unit suite needs an undeclared package

**Attempted:** A tests.yml workflow (pip install -r requirements.txt, then pytest) called from fly-deploy.yml with `needs: test`, so a red suite blocks the deploy.

**Why it didn't work:** fastapi.testclient needs httpx. It is installed on this machine (pulled in by other tools) but is not in requirements.txt or requirements-dev.txt, so a clean CI install would fail at collection. The /improve batch rules forbid adding dependencies.

**What we tried instead:** Nothing committed; logged under Needs you (declare httpx in requirements-dev.txt, install that in CI, then add the gate).

**Status:** Open

**Tags:** ci, fly-deploy, pytest, httpx, requirements

### 2026-12-18 — The first login switch was undone by a check that was too strict

**Attempted:** Moving the dashboard to its read-only login, with a check that every page came back byte for byte the same.

**Why it didn't work:** `/ack-status` sorts tied rows in either order from load to load, on any login. The check read that as a difference and put the old login back.

**What we tried instead:** Loaded the page 30 times on the old login: both orders appeared, with the same 100 rows. The check now compares rows regardless of order, and the second switch passed.

**Status:** Resolved. The page's sort is still open: add `isa_control_number` to its ORDER BY.

**Tags:** login, verification, ordering, ack-status
