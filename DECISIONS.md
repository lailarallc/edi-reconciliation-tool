# edi-reconciliation-tool — Decisions Log

Permanent record of choices that should survive session turnover.
If a decision is reversed, strike it through and add the replacement
below — don't delete.

---

## Format

Each entry:
- **Date** — when decided
- **Decision** — one sentence, imperative voice
- **Why** — the reasoning, including what was tried and rejected
- **Scope** — what this applies to (file, chunk, deliverable, or "global")
- **Do not** — explicit anti-instructions, if any

---

## Data Integrity

### 2026-07-13 — Derive all partner invoice numbers from PO number, not ISA counter
- **Why:** ISA counter resets per `generate()` chunk call. With 17–51 chunks per partner, invoice numbers collided — `payment_agg` summed payments across all collisions, inflating `short_pay` from $440K to $17M. The national mass retailer already used PO-derived invoice numbers; distributor A and distributor B now match.
- **Scope:** `corpus/generator/partners/unfi.py`, `corpus/generator/partners/kehe.py`
- **Do not:** Use ISA counter for any identifier that participates in cross-document joins (invoice numbers, PO references). ISA control numbers for X12 envelopes are fine — they're unique within a single interchange.

---

## Architecture & Pipeline

### 2026-06-10 — Use Makefile + Python script for orchestration, not Dagster
- **Why:** Dagster is a full platform (daemon, scheduler, UI) that adds setup complexity without adding value to the portfolio story. The pipeline is linear (generate → parse → stage → match → serve). A Makefile is more transparent for a technical reviewer to follow.
- **Scope:** Global pipeline orchestration
- **Do not:** Add Dagster or any other orchestration platform in v1. If the pipeline grows to need scheduling, that decision gets its own entry.

### 2026-06-10 — Use multi-path key resolution (PO → ASN → Invoice), not a single PO anchor
- **Why:** In real EDI traffic, 820s (and sometimes 810s) arrive without PO references — especially from distributors like UNFI. A PO-only anchor would drop real-world documents. The three-tier fallback (PO Number primary, ASN/BOL secondary, Invoice Number tertiary) mirrors what a real engagement would need and is more defensible to technical evaluators. User confirmed: "in real life it is possible you don't have the PO so you have to look at the docs."
- **Scope:** `int_document_links.sql`, matching key schema globally
- **Do not:** Use bilateral match tables (850↔856, 856↔810 separately) — rejected in favor of the link-table approach.

### 2026-06-10 — Put matching logic in dbt (SQL), not Python
- **Why:** Deliberate portfolio signal — shows platform-integrated data engineering, not just scripting. Python layer handles parsing and loading only. Match logic in SQL is also easier for a technical evaluator to audit.
- **Scope:** U5 and all mart models
- **Do not:** Move match logic into Python for convenience.

### 2026-06-10 — Treat the discrepancy ledger as a first-class deliverable, not a test fixture
- **Why:** The ledger records exactly what was injected into the synthetic corpus, allowing the matching engine to be scored: found / missed / false-positive. This is the equivalent of the trade-spend diagnostic's 59-check pattern. It demonstrates to a potential client how the engine would be validated on their real data.
- **Scope:** U1, U2, U5 validation script
- **Do not:** Treat the ledger as internal-only scaffolding to be discarded after testing.

---

## Data & Schema

### 2026-06-10 — Use Postgres on the Cinderhaven platform, not DuckDB
- **Why:** The Cinderhaven data platform is live and is the SSOT for ~20 projects. Using Postgres keeps the matching models platform-integrated, which is part of the portfolio story. DuckDB was considered only when platform availability was uncertain; that uncertainty was resolved when user confirmed "it is the SSOT datasource for like 20 projects now."
- **Scope:** Database choice globally
- **Do not:** Introduce DuckDB as a "simpler" alternative.

### 2026-06-10 — Generate corpus from Cinderhaven canonical data, not independently random data
- **Why:** Dollar values in the exception mart must tie to canonical Cinderhaven revenue figures to be internally consistent with the platform story. Fully random synthetic data would not serve the Cinderhaven platform coherence narrative.
- **Scope:** Corpus generator (U1, U2)
- **Do not:** Generate documents with arbitrary dollar amounts. Pull from `CINDERHAVEN_CANONICAL.md` and register the new corpus seed there.

### 2026-06-10 — Store UoM conversion factors as a dbt seed CSV, not hardcoded in SQL or Python
- **Why:** Auditable, version-controlled, easily extended per engagement. A domain expert can open the CSV and verify the values. Hardcoded conversion factors are invisible and brittle.
- **Scope:** `transforms/seeds/uom_conversions.csv`
- **Do not:** Hardcode eaches/cases/inner-pack ratios in Python or SQL.

---

## Visualization

### 2026-06-10 — D3 lifecycle visual is a standalone SVG at LinkedIn dimensions (1200×628px) that also embeds in the dashboard
- **Why:** The visual is the primary distribution mechanism (LinkedIn hook). It must work without the dashboard being live. Embedding in the dashboard is secondary.
- **Scope:** U7, `visuals/po_lifecycle.svg`
- **Do not:** Make the lifecycle visual depend on the dashboard being deployed to share it.

---

## Output Formats

### 2026-06-10 — Dashboard layout: dollar-ranked exceptions above the fold; 997 ACK status as a clearly separated secondary layer labeled "For EDI/Ops Teams"
- **Why:** The portfolio piece is positioned at CFO/controller audiences. Revenue leakage and chargeback risk are the hook. 997 is operational, not revenue-facing; it belongs in a secondary layer so it doesn't dilute the CFO signal. Ordering is non-negotiable.
- **Scope:** U6, dashboard layout
- **Do not:** Merge 997 status into the main exception list. Keep it visually distinct and clearly labeled.

---

## Writing & Voice

### 2026-06-10 — Failure pattern catalog targets EDI coordinators and controllers, not technical implementers
- **Why:** The catalog is a deliverable for the prospect/client audience, not a developer reference. No jargon left unexplained. One sentence on what it is, root cause, detection logic, dollar formula, fix.
- **Scope:** U8, `catalog/failure_patterns.md`

---

## Scope

### 2026-06-10 — Synthetic corpus only in v1; no real-data client upload path
- **Why:** The portfolio piece uses synthetic data to prove the concept and position Lailara to run real-data engagements as paid work. User clarified: "the brief uses synthetic to show/prove the concept so people hire me to work on their real data." Real-data ingestion is built during a paid engagement, not in the portfolio piece.
- **Scope:** Global scope boundary
- **Do not:** Add a file upload UI or real-data ingestion path in v1.

### 2026-06-10 — All five deliverables required in v1; no deadline
- **Why:** User confirmed all five must land: exception dashboard, D3 lifecycle visual, failure pattern catalog, synthetic X12 corpus + generator, matching SQL/dbt models. No prioritization or staged drop. "There is no deadline."
- **Scope:** PLAN.md arc, definition of done
- **Do not:** Ship with any of the five deliverables missing.

### 2026-06-10 — Include 997 acknowledgment tracking in v1
- **Why:** User confirmed: "i want to include it." 997 is part of the complete reconciliation story, even though it is ops-facing rather than CFO-facing.
- **Scope:** R8, U5 (`int_997_match.sql`), dashboard secondary layer

---

## EDI Document Conventions

### 2026-06-13 — Synthetic corpus stores ISA interchange control in AK1 of 997 ACKs, not GS group control
- **Why:** ISA counters start at 1001/2001/3001 per partner; GS counters start at 1. The dbt join in `int_997_match.sql` is `isa_control_number::integer = acknowledged_gs_control`. Storing GS control in AK1 means the values are always ~1000 apart and the join produces zero matches. The X12 standard says AK1 should carry GS group control, but our synthetic corpus avoids maintaining a separate `gs_control_number` staging column by storing ISA control instead. The comment in `int_997_match.sql` documents this deviation. Real-world deployments must store and join on GS control.
- **Scope:** `corpus/generator/partners/walmart.py`, `unfi.py`, `kehe.py`; `transforms/models/marts/int_997_match.sql`
- **Do not:** Store GS group control in `_make_997()` calls in the synthetic generators — they produce zero 997 matches. Do not remove the comment in `int_997_match.sql` that explains the deviation.

---

## Corpus Generator Conventions

### 2026-06-10 — CASE_PACK dict in x12_utils.py is a maintained copy of the FROZEN seed_config.py block
- **Why:** Generators can't cross-import from cinderhaven-data-platform. The FROZEN block in seed_config is stable by definition (editing it re-baselines the entire portfolio). Copying it into x12_utils.py is safe; drift risk is low. If the FROZEN block ever changes, x12_utils.CASE_PACK must be updated in the same PR.
- **Scope:** `corpus/generator/x12_utils.py`, all partner generators
- **Do not:** Import seed_config.py from across repos. Do not derive case_pack_qty from the Postgres schema — it's not guaranteed to be present on all partners' order_lines tables.

### 2026-06-13 — Cascade-aware validation contract (Option A): preserve single-status mart semantics; express expected-surface map in corpus/validate.py
- **Why:** Finding #16 identified five structural causes of ledger↔mart divergence. Option A keeps the matching engine's single-status CASE semantics (a line failing an earlier check never reaches later checks — this mirrors real four-way match triage and is honest). The expected-surface map in `corpus/validate.py` documents explicitly which ledger classes surface as which mart classes (e.g., shipped_not_invoiced injection beyond tolerance → qty_mismatch in mart; mapping_drift → ordered_not_asnd). Option B (multi-status mart) would double-count dollar impact and require rewriting every mart consumer. Option C (weaker injector) would make the recall claim circular. Option D (document-only) leaves `make validate` broken.
- **Scope:** `corpus/validate.py`, `corpus/generator/injector.py`, `transforms/models/marts/` (unchanged), dashboard footnotes
- ~~**Do not:** Replace the CASE precedence in `int_four_way_match.sql` with multi-status rows (Option B) without a new DECISIONS.md entry and a dashboard aggregation rewrite.~~ Superseded 2026-12-09 ("More than one flag per line"): flags sit beside the unchanged CASE precedence; a line's dollars count once, so no aggregation double counts.

### 2026-06-10 — Generators produce clean documents (empty ledger); Injector owns all discrepancy injection
- **Why:** Separating generation from injection keeps the generators deterministic and testable in isolation. Structural partner quirks (Walmart CA→EA UoM, UNFI missing PRF on 820, KeHE multi-HL) are built into the generators as realistic document patterns but do NOT themselves write to the ledger. The Injector applies genuine mismatches (off-by-1 quantities, short payments, removed ASNs) and records them. This means the ground truth is entirely controlled by the Injector, not scattered across generators.
- **Scope:** `corpus/generator/partners/*.py`, `corpus/generator/injector.py`
- **Do not:** Have generators write to the ledger. Do not treat generator structural quirks as discrepancies — they are expected behavior that the matching engine's UoM conversion and key resolution must handle, not find as exceptions.

---

## Python Conventions

### 2026-06-10 — Use TYPE_CHECKING guards in package __init__.py; callers import from submodules directly
- **Why:** Eager imports from submodules in `__init__.py` cause a RuntimeWarning in Python 3.12+ when running a submodule as `__main__` (e.g., `python -m corpus.generator.base`). The parent package is imported first, which imports the submodule, which then can't be set as `__main__`. Moving submodule imports under `TYPE_CHECKING` eliminates the warning. Callers import directly from the submodule path (`from corpus.generator.base import CanonicalOrder`), which is more explicit anyway.
- **Scope:** All `__init__.py` files in this project
- **Do not:** Import from sibling submodules at the top level of an `__init__.py`. Define Protocols, dataclasses, and type aliases inline; reference submodule types in `TYPE_CHECKING` blocks only.

### 2026-06-10 — Starlette 1.0+: request is first arg to TemplateResponse, not a context dict key
- **Why:** Starlette 1.0.0 changed `TemplateResponse(name, context)` to `TemplateResponse(request, name, context)`. The old signature silently passes the context dict as the template name to Jinja2, which raises `TypeError: unhashable type: 'dict'` in the LRU cache at request time (not import time — the app starts fine). All five dashboard route handlers were updated. Starlette 1.0+ automatically injects `request` into the template context from the first arg.
- **Scope:** All `templates.TemplateResponse(...)` calls in `dashboard/app.py` and any future route files.
- **Do not:** Put `request` inside the context dict. Pass it as the first positional argument: `templates.TemplateResponse(request, "template.html", {...})`.

---

## Deployment

### 2026-06-11 — Use flycast internal hostname + manual secret for cross-app Postgres on Fly.io; skip `fly postgres attach`
- **Why:** `fly postgres attach` authenticates as the Postgres superuser, which requires the cluster's internal superuser password — not the app-user credentials. On cinderhaven-db, these differ. `fly secrets set DATABASE_URL="postgresql://user:pass@<app>.flycast:5432/db"` achieves the same result without superuser auth. The `.flycast` hostname is Fly's internal DNS — only reachable within the same Fly org's private network, so credentials aren't exposed publicly.
- **Scope:** Any future Fly.io deployment that connects to cinderhaven-db or another shared Fly Postgres cluster
- **Do not:** Use `fly postgres attach` on cinderhaven-db — it will fail. Do not use the public `.fly.dev` hostname in DATABASE_URL — it routes through the public internet and would require TLS configuration.

---

### 2026-06-16 — No pricing text in any web-served file
- **Why:** `dashboard/static/po_lifecycle.svg` contained "$18K–$30K engagement for specialty food brands" and was publicly accessible at `/static/po_lifecycle.svg`. Pricing is private-only — it belongs in internal briefs, not on the live site. Found and removed during round 2 review.
- **Scope:** All files under `dashboard/static/`, `dashboard/templates/`, and any other directory served by FastAPI
- **Do not:** Put engagement pricing, rate cards, or fee ranges in any file that the web server can serve. Keep pricing in project briefs and planning docs only.

---

## Dashboard Conventions

### 2026-06-16 — Two-layer sanity guard for lifecycle visual: server-side dollar cap + client-side validation fallback
- **Why:** The 820 corpus generator inflates PAID because RMR segments are at line-item grain (documented in `docs/finding-820-rmr-grain.md`). Rather than wait for the generator fix, the dashboard defends itself: (1) `lifecycle.py` caps `total_paid_dollars` at `total_invoiced_dollars` before computing case-equiv, and (2) `lifecycle.js` runs `isValid()` — if PAID > INVOICED after server processing, falls back to canonical data with `source: "validation-fallback"` subtitle. This pattern is correct even after the generator is fixed — PAID > INVOICED is structurally impossible in a real four-way match, so the guard catches any future data issue.
- **Scope:** `dashboard/routes/lifecycle.py`, `dashboard/static/js/lifecycle.js`
- **Do not:** Remove the server-side cap or client-side guard after fixing the 820 generator — they protect against any future data integrity issue, not just this one bug.

---

## Credentials

### 2026-07-20 — SU_PASSWORD in cinderhaven-data-platform/.env is the authoritative credential for the postgres role on cinderhaven-db
- **Why:** POSTGRES_PASSWORD drifted from the live password (spinrate went down with 503). SU_PASSWORD is what Fly uses to set the superuser password — it's always current. POSTGRES_PASSWORD, OPERATOR_PASSWORD, and DATABASE_URL must be manually synced to match SU_PASSWORD whenever it changes.
- **Scope:** All repos and Fly apps that connect to cinderhaven-db as the postgres user
- **Do not:** Trust POSTGRES_PASSWORD as authoritative without verifying it matches SU_PASSWORD. When rotating credentials, update SU_PASSWORD first, then sync the others.

---

## Reversed / Superseded

When a decision is overturned:
1. Strike through the original entry above (don't delete)
2. Add a new entry below with the replacement decision
3. Note the link in both directions

This preserves the history of why something is the way it is.

---

### 2026-06-17 — Short-pay gap is dollar-denominated, not case-denominated
- **Why:** The `paid` case count is reverse-engineered from `total_paid_dollars / avg_unit_price`. SKU price variation means the case-equivalent can round to equal invoiced even when the dollar shortfall is real. Displaying cases for this gap is misleading.
- **Scope:** PO lifecycle visual, any future display of the invoiced→paid gap
- **Do not:** Revert to case-count delta for the short-pay callout pill

---

### 2026-12-04 — Exposure dollars are labeled as planted-error dollars with the planting rate
- **Why:** "Total Exposure $6.0M" (11.4% of corpus revenue) is that size only because the generator planted errors at 30%. Read bare, it looks like a brand's loss estimate.
- **Scope:** Dashboard headline and the four exposure class cards (branch fix/misleading-figures, fc55e5d). `PLANTING_RATE` in dashboard/routes/exceptions.py is pinned by test to the generator's `--injection-rate` default.
- **Do not:** Show a planted-error dollar total without "test corpus" and the planting rate beside it, or call it exposure, risk or loss.

### 2026-12-04 — Partner filters carry label keys, not partner codes (supersedes the 2026-11-06 "filter values keep the IDs")
- **Why:** Option values, ?partner= and drill-down JSON are page data on pages with Cinderhaven dollar figures; they carried UNFI/KEHE/WALMARTUS.
- **Scope:** dashboard/labels.py `partner_key`/`partner_from_key`; every route taking `partner`; catalog and lifecycle drill-down JSON (da0ad9d, branch).
- **Do not:** Accept a raw partner code as a filter value, or return partner_id/po_number/invoice_number in JSON beside dollar figures.

### 2026-12-04 — A 997 acknowledges a document only if dated on or after it, within 7 days
- **Why:** ISA control numbers restart every generator chunk; joining on the number alone fanned each document out to one row per chunk (487,211 rows) and let older 997s acknowledge newer documents.
- **Scope:** transforms/models/marts/int_997_match.sql, var `ack_lookahead_days` (a9be827, branch, not yet run on Postgres).
- **Do not:** Join 997s to outbound documents on control number alone.

### 2026-12-04 — Unit conversion uses each SKU's case pack (Shawn's ruling 1)
- **Why:** A flat 12 per case misread the 15 SKUs that pack 24 or 6, producing false shipped-not-invoiced rows; a new UoM invoice leg on top would only relabel them.
- **Scope:** transforms/seeds/sku_case_packs.csv (from corpus/generator/x12_utils.CASE_PACK; tests/test_case_packs.py keeps them equal), int_four_way_match. The 810 leg mirrors the 856 leg with the unchanged one-case tolerance.
- **Do not:** Reintroduce a per-partner or flat EA/CA factor.

### 2026-12-04 — 852 gap: lifetime window, flag only gaps over 5% of lifetime purchases (Shawn's ruling 2)
- **Why:** Scales with volume; a one-case tolerance would flag nearly every high-volume item. Stated on /catalog before any count under it was seen.
- **Scope:** int_852_match `tolerance_852_pct` (0.05), catalog card, catalog/failure_patterns.md.
- **Do not:** Change the 5% after seeing counts or recall; any change is a new ruling, recorded before the run.

### 2026-12-04 — Recall counts a planted error found only on partner, order batch and PO (Shawn's ruling)
- **Why:** The old validator credited 852/997 entries and unresolved ISAs to any partner's row, and resolved ISA numbers across generator chunks where they recur, so its recall could not fail. The post's "six of seven kinds found" rests on that number.
- **Scope:** corpus/validate.py `validate` (strict) vs `validate_legacy` (reported beside it); 852 on partner + item; 997 on partner + batch + acknowledged document (997 ISA − 1). Rule stated on /catalog (fa49e21) before the validator changed.
- **Do not:** Reintroduce a partner-level fallback, or change any detection check after seeing recall numbers.

### 2026-12-06 — Documents carry true cases; quantity tolerance 0 cases, reported beside 1 case (Shawn's rulings)
- **Why:** The order data is in eaches, priced per each; the generator wrote them as cases, so every document quantity was 6-24 times too high and every case price was an each price. In true cases every line is whole, and a one-case allowance passes a two-case order that arrives half short. Stated in catalog/failure_patterns.md ("Units and quantity tolerance") before any count under it was seen.
- **Scope:** corpus/generator partners and injector (overshipment drawn in eaches as before, rounded up to whole cases); dbt var `tolerance_qty_cases` default 0; int_852_match converts cases to eaches; fct_exceptions prices the 852 gap per each. Every gate reports counts at 0 and 1 case.
- **Do not:** Write canonical eaches as cases. Change the tolerance after seeing counts; any change is a new ruling, recorded before the run.

### 2026-12-06 — Recall misses stay misses, reported with their cause; hidden plants named by the flag that hides them (Shawn's ruling)
- **Why:** 7 mapping-drift plants are missed (1,353 of 1,360 found), each sitting on one line of a split shipment with a second planted error. Replanting or changing the rule to clear them would be post-hoc tuning; a score with a real, explained miss is more believable than 100%. The "catches what it planted" claim is withdrawn.
- **Scope:** corpus/validate.py recall notes (hidden-behind counts and miss causes, counted from the run); README; methodology on /catalog and in catalog/failure_patterns.md. More than one flag per line is logged in PLAN.md (L1) as a later job.
- **Do not:** Replant, reseed or change a detection rule to clear the misses. Do not claim every planted error is found.

### 2026-12-09 — More than one flag per line; a line's dollars count once (PLAN L1, asked for by Shawn; rule written before any count under it)
- **Rule:** Each line check is its own flag, tested wherever the documents it compares exist, whatever the line's main status:
  - missing ASN: no 856 for the line (as before; always first).
  - UoM mismatch: 856 leg (order vs ship notice, ship notice in another UoM) or 810 leg (order vs invoice, invoice in another UoM), outside the quantity tolerance. One flag per line; the 856 leg is named when both apply (as before).
  - quantity mismatch: order vs ship notice outside tolerance, ship notice in the PO's UoM.
  - shipped vs. invoiced gap: ship notice and invoice both present, outside tolerance.
  - short pay: unchanged (2026-12-05 second flag, one row per invoice).
  `match_status` and its cascade are unchanged; it stays the line's main status.
- **Dollars, once per line:** a line's quantity dollars are counted on its first flag in cascade order (missing ASN, UoM, quantity, shipped vs. invoiced). Each later flag on the same line is its own exception row with `dollar_impact` 0; its own gap is kept in `flag_dollars`, and `dollars_counted` says which row carries the line's dollars. Where the main status is one of these classes, the first flag is the main status, so those rows keep today's dollars. Short pay keeps its own dollars as since 2026-12-05: it is the payment leg at invoice grain, not a second count of a quantity gap.
- **Why:** Two flags on one line usually measure one gap from two documents (short shipped and invoiced in full is both a quantity mismatch and a shipped-vs-invoiced gap of the same cases). Summing both would count those dollars twice. Counting on the first flag keeps every sum of `dollar_impact` (cards, total, drill-down totals) free of double counts with no consumer rewrite, and keeps triage order the same as the main status.
- **Scope:** transforms/models/marts/int_four_way_match.sql (`is_uom_mismatch`, `is_qty_mismatch`, `is_shipped_not_invoiced`, `first_flag`; `uom_leg` set wherever the UoM flag is), fct_exceptions.sql (`flag_dollars`, `dollars_counted`), the cascade notes on / and /catalog and in catalog/failure_patterns.md. Supersedes the 2026-06-13 "Do not" on multi-status rows (that entry's validation contract stands). corpus/validate.py reads flagged rows, so planted errors behind an earlier flag now count as found where their own flag fires.
- **Do not:** Sum `flag_dollars` into any total, or give a later flag on a line its own `dollar_impact`. Do not change `match_status` precedence for this; the flags sit beside it.

### 2026-12-09 — The 2026-12-06 rule stands; the four cleared drift misses come from hidden flags now shown, detection unchanged (owner ruling)
- **Ruling:** The 2026-12-06 "Do not" stands: no detection rule is changed to clear a miss. Four of the seven mapping-drift misses clear under the 2026-12-09 multi-flag rule (7 → 3 in that run) because flags that an earlier status on the line used to hide are now shown. Detection is unchanged.
- **Checked in the diff (origin/main...multiflag, 0518700):** each flag's test is the same comparison as its cascade branch: same tolerance vars (`qty_tol`), same UoM conversion (`shipped_qty_normalized`, `invoiced_qty_normalized`), same UoM test. `match_status` and its cascade are unchanged. corpus/validate.py changes only its note text; its matching rule (partner, batch, PO) is unchanged. What changed is that a check is no longer stopped by an earlier status on the line. That includes Shipped, Not Invoiced (`asnd_not_invoiced`), which is not an exception class: a quantity or ship-notice UoM gap on a line with no invoice, and an invoice UoM gap on a line with no ship notice, now show as flags.
- **Scope:** recall notes, README, methodology on / and /catalog, the blog post's recall figures.
- **Do not:** Describe the cleared misses as a detection fix or a rule change. Do not change any check's comparison, tolerance or conversion to clear the three remaining misses.

### 2026-12-12 — A production backup includes every schema its views read, and is read back on a UTF8 copy named cinderhaven
- **Why:** The 2026-12-12 dump of edi_marts/edi_raw/edi_staging could not restore: edi_staging's views read edi_raw_prev_20261205. A backup that cannot restore is not a backup. dbt sources hard-code the database `cinderhaven` and the SQL holds non-ASCII comments, so a rehearsal copy must be UTF8 and carry that name.
- **Scope:** Every production backup and rehearsal in this repo (edi_marts swaps, raw rebuilds).
- **Do not:** Dump a schema without first listing the schemas its views depend on (`pg_depend` join `pg_rewrite`). Do not rehearse on a scratch database created with the Windows default encoding.
- Decided by Claude under the fork policy, 2026-12-12; for Shawn's after-the-fact review.

### 2026-12-16 — Dispute urgency and still-disputable are judged on the day the page is read (/improve)
- **Why:** fct_exceptions.dispute_urgent is fixed at mart build time and has no lower bound, so every expired window read as urgent. The corpus ends in 2026, so every row showed the red urgent badge, every card "Dispute expiring", and the catalog drill-down called expired rows "still disputable". The 2026-06-10 plan (U6) defines urgent as closing within 7 days. A false "still disputable" is copy that the data does not support.
- **Rule:** urgent = dispute_window_expires_at between today and today + 7 (DISPUTE_URGENT_SQL in dashboard/routes/exceptions.py). Still disputable = expires today or later; expired = before today; no window (852, 997) = neither.
- **Scope (every reader of urgency in the dashboard):** the hero cards' any_urgent (get_exception_summary), the exception rows (get_exceptions), /api/catalog/drilldown rows and summary, /api/lifecycle/drilldown rows. Not changed: the mart column (needs a production rebuild; Needs you) and the integration test tests/test_matching.py::test_dispute_urgent_matches_computed_expiry, which still asserts the old meaning against the mart.
- **Do not:** Read fct_exceptions.dispute_urgent in any dashboard query, or count a row as still disputable from the urgent flag.
- Decided by Claude under the fork policy (recorded principle: artifact-fed copy), 2026-12-16; for Shawn's after-the-fact review.

### 2026-12-16 — Every dashboard sum and ranking of dollar_impact uses its magnitude (/improve)
- **Why:** shipped_not_invoiced is signed (2026-07 design). The hero cards already sum abs(dollar_impact); four other readers used the signed value, so over- and under-billed amounts could net, and over-invoiced rows sorted last and fell past the row limit.
- **Scope (enumerated):** get_callout_stats (lifecycle callouts) sums abs; get_exceptions, /api/catalog/drilldown and /api/lifecycle/drilldown order by abs(dollar_impact) desc; the catalog drill-down summary (count, dollars, still disputable, expired) is computed with window aggregates over every matching row, not the returned page, and the page says "top N shown by dollar impact" when shorter. Per-row dollar_fmt keeps its sign.
- **Do not:** Add a sum(dollar_impact) or order by dollar_impact without abs() in dashboard/. Do not compute a drill-down summary from the returned page.
- Decided by Claude under the fork policy, 2026-12-16; for Shawn's after-the-fact review. On the live marts the shipped-vs-invoiced counted dollars are $0 (multi-flag, 2026-12-12), so no live card figure is expected to move; not verified against the database.

### 2026-12-16 — Safe defaults taken for the owner during /improve
- No CI test gate added to fly-deploy: the unit suite imports fastapi.testclient, which needs httpx, and httpx is not in requirements.txt or requirements-dev.txt. Adding a dependency is the owner's call (Needs you).
- CLAUDE.md left as is: its "work on main by default" section conflicts with the global worktree rule (2026-11-11), and its voice line is still the template placeholder. Doctrine conflict; owner's call.
- The mart's dispute_urgent column and its integration test are left unchanged until a planned production rebuild.

---

### 2026-12-24: The refresh job uses the tool's own writer login (replaces the login source of 2026-12-18)
- **Decision:** `dbt-refresh.yml` takes its login from `EDI_WRITER_DATABASE_URL` on the dashboard's app and refuses any user but `edi_reconciliation_tool`. The loader, the dbt profile and the live tests have no default user.
- **Why:** nothing may log in as `postgres` once its password is rotated at go-live. The platform's owner-run login script creates this login and sets the secret.
- **Do not:** merge this before that login exists. The merge changes `dbt-refresh.yml`, which starts a real rebuild of `edi_marts.fct_exceptions`.
- **Grant:** the job grants `edi_reconciliation_reader` select on the new table. The default privileges of 2026-12-18 cover only tables `postgres` creates.

### 2026-12-18: The refresh job has its own login source; the dashboard's login is read-only
- **Decision:** `dbt-refresh.yml` takes its login from cinderhaven-db itself (`OPERATOR_PASSWORD`, the secret the fleet rotation sets), masked, and no longer from the dashboard's `DATABASE_URL`. The dashboard uses `edi_reconciliation_reader`: select on `edi_marts` only, default read-only, no superuser. Default privileges let it read tables that `postgres` creates in `edi_marts`, and the job rolls back if the login cannot read the rebuilt table.
- **Why:** The dashboard held the database's superuser login and only ever reads. The job borrowed that login, and failed whenever the app's machine was asleep. Owner approved 2026-12-18 (OWNER-DECISIONS-2026-12-18 item 8).
- **Do not:** Point the job back at the dashboard's `DATABASE_URL`. Grants follow a schema when it is renamed, so a swap that renames another schema to `edi_marts` must first grant `edi_reconciliation_reader` usage, select on all tables and the default privileges on the new schema, or the dashboard goes dark.
- **By hand:** `workflow_dispatch` rehearses by default: it rebuilds, reports, and rolls back. Untick `dry_run` for a real run.
