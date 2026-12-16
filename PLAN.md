# edi-reconciliation-tool — Current Work Plan

The current arc of work. Updated when the arc changes, not every
session. For session-by-session state, see HANDOFF.md.

---

## Goal — 2026-06-10 (clarify)

Build a portfolio piece demonstrating complete EDI content-level reconciliation — four-way match (850/856/810/820), 852 sell-through, and 997 acknowledgment tracking — across three synthetic trading partners (Walmart, UNFI, KeHE), structured to lead with CFO-visible dollar impact and prove the full methodology.

## Why this arc, why now

Next #3 on the portfolio priority list. Extends EDI Pre-flight from "is this document valid?" to "do these documents agree?" and consolidates ~30 backlog EDI items into one build. The complete piece makes Lailara the most credible EDI-literate data consultancy in the niche.

## Business question this arc answers

For a specialty food brand with 3+ EDI trading partners, where are the content-level mismatches across 850/856/810/820 documents, and what revenue is leaking or at chargeback risk because no one is reconciling them?

## Scope confirmed (2026-06-10)

**In v1:**
- Four-way match: 850 (ordered) vs 856 (shipped) vs 810 (invoiced) vs 820 (paid)
- 852 sell-through reconciliation (UNFI/KeHE distributor channel)
- 997 acknowledgment tracking
- Synthetic X12 corpus only — three partners with partner-specific quirks
- Structure: CFO-visible dollar impact leads; complete picture across all components follows

**All five deliverables required, no deadline:**
- Exception dashboard (web app)
- PO lifecycle D3 visual (the LinkedIn hook)
- Failure pattern catalog
- Synthetic X12 corpus + generator
- Matching SQL/dbt models

**Out of scope for v1:**
- Real-data client upload path (real data = paid engagement)
- Real-time/streaming reconciliation
- 830 forecast accuracy
- EDI onboarding diagnostics

## Tasks

Work in vertical slices — one section/feature end-to-end before moving
to the next. Visualizations get reviewed in their own slice, not
deferred to a polish phase.

Full plan: `docs/plans/2026-06-10-001-feat-edi-reconciliation-pipeline-plan.md`

**Phase 1 — Foundation**
- [x] U1: Discrepancy ledger schema + corpus generator scaffold
- [x] U2: Synthetic X12 corpus (Walmart, UNFI, KeHE)
- [x] U3: Pre-flight parser extension (all 6 doc types)
- [x] U4: Staging tables + dbt staging models
- *Gate: domain expert reviews corpus + ledger; tolerance thresholds confirmed*

**Phase 2 — Matching engine**
- [x] U5: Key resolution + four-way match + 852 + 997 + exception mart
- *Gate: validation script shows 100% recall, 0 false positives*

**Phase 3 — Portfolio surface**
- [x] U6: FastAPI/HTMX exception dashboard (CFO-first layout)
- [x] U7: D3 PO lifecycle visual (standalone SVG + dashboard embed)
- [x] U8: Failure pattern catalog (7 exception classes)
- [x] U9: Deployment + orchestration (Makefile + Fly.io)

## Definition of done for this arc

- [x] Exception dashboard live at subdomain, showing all failure classes with dollar values
- [x] PO lifecycle D3 visual renders and is LinkedIn-shareable
- [x] Failure pattern catalog page published
- [x] Synthetic X12 corpus committed to repo with generator script
- [x] Matching SQL/dbt models in repo, documented
- [x] 997 acknowledgment failure class visible in dashboard

---

## Figure-honesty fixes — 2026-12-04 (branch fix/misleading-figures, not merged)

- [x] 1. Exposure + four class totals labeled as planted-error dollars with 30% rate
- [ ] 2. Missing 997: model fixed + rate card (done on branch); live old→new count pending DB run
- [ ] 3. 852 gap check — held: premise (ordering cycle) not in the data; ruling needed on tolerance
- [ ] 4. UoM invoice leg — held: flat 12/case conversion vs 24/6-count SKUs; methodology note done
- [x] 5. No real partner code in page data beside dollar figures
- [ ] 6–8. Integration tests, recall validation, deploy, live text check — blocked on DB access

## Units-as-cases rebuild — 2026-12-06 (done, live)

- [x] Documents carry true cases; tolerance 0 cases, reported beside 1 case
- [x] _prev schemas renamed with a date; nothing dropped
- [x] P1–P4 on production, gate exact incl. 7 drift misses (1,353 of 1,360)
- [x] Swap, merge (283d01e), deploy, live check against GATE-UNITS.md
- [x] Blog samples regenerated in true cases
- [ ] Owner ruling on releasing the blog samples

---

## Improvement pass — 2026-12-16 (/improve batch, branch claude/improve-2026-12-16, not merged)

**Goal:** Improvement pass: dashboard urgency and signed-dollar fixes left open by the 2026-09-23 audit.

**Why this arc, why now:** Scheduled /improve batch (due list 2026-12-16; last audit 2026-09-23, next due 2026-12-22). No owner interview (batch rule); open items from HANDOFF 2026-12-14 and the 09-23 audit count as owner concerns. Audit found: of the 09-23 findings, the drill-down limit is bounded (le=500) and the suite is green (301 passed, 49 skipped), but dispute urgency still marks every expired window urgent, and four dashboard readers still sum or sort signed dollars.

**Tasks:**
- [x] Urgency judged on the day the page is read; catalog "still disputable" counts open windows, not urgent flags (38f3b3d)
- [x] Callouts sum magnitudes; row lists rank by magnitude; catalog summary covers every matching row (9e2c52a)
- [x] Remove the signed-dollar comment from three queries that read no dollars (09f01fc)
- [x] Code review findings: pin the urgency fragment and the catalog abs() window sum in tests (d2204f5)

**Out of scope (with reason):**
- CI test gate before fly deploy: needs httpx declared (new dependency; owner).
- fct_exceptions.dispute_urgent lower bound or drop, plus its integration test: needs a production rebuild (owner).
- Date bar overflow at 375 px on / and /catalog: needs live data to render the bar; not checkable without the database.
- Deterministic paging tiebreaker for abs(dollar_impact) ties in /api/lifecycle/drilldown (code review residual risk; pre-existing).
- Catalog and lifecycle JS show an open window more than 7 days out with the expired badge (pre-existing; unreachable while every corpus window has closed).
- Deferred #14 and #18 below (unchanged); CLAUDE.md template voice line and main-vs-worktree conflict (owner).

**Definition of done:**
- No dashboard query reads fct_exceptions.dispute_urgent (tests/test_dispute_urgency.py).
- No dashboard sum or ranking of dollar_impact without abs(); catalog summary from window aggregates before LIMIT (tests/test_signed_totals.py).
- Unit suite green with DB env cleared: 311 passed, 49 skipped.

---

## Arc history

When an arc completes, archive its goal, completion date, and outcome
here. Then start a new arc above. Provides continuity without bloating
the active plan.

### 2026-06-10 — EDI reconciliation pipeline (v1)
- Outcome: All 9 units shipped. Synthetic X12 corpus (Walmart/UNFI/KeHE), dbt four-way match engine, FastAPI/HTMX exception dashboard, D3 lifecycle visual, failure pattern catalog, Fly.io deploy. Live at https://reconcile.lailarallc.com
- Tag: v1.0.0 (2026-06-11)

---

## Deferred code-review findings

From the /ce:code-review pass (2026-06-11). These were triaged out of the immediate fix wave.
Fixed items (#4, #5, #23, #22, #11, #15) are committed; #12, #16, #17, #24 cleared. Remaining open: #14, #18, #19 (all P2–P3, low priority).

| # | Severity | Finding | Files | Notes |
|---|---|---|---|---|
| #12 | ~~P2~~ | ~~Untested injector types~~ | — | **Cleared 2026-06-16.** `make validate` proves 100% recall on all 6 visible ledger classes against live marts — mapping-drift and 997-missing-ack are both validated end-to-end. |
| #14 | P2 | Conditional assertion in `test_walmart_uom_normalization` — the assertion (`matched >= 1`) holds only if the injection rate leaves some clean Walmart orders; could become vacuous after injection-rate changes | `tests/test_matching.py:155` | Monitor if injection rate is raised above ~0.5 |
| #16 | ~~P1~~ | ~~Double-injection divergence~~ | — | **FULLY RESOLVED AND VERIFIED 2026-06-14.** Option A implemented (f80c65b/bff1122/11f0cf8); `make validate` PASSES end-to-end (1166040 — 3 validator bugs fixed during live run). 100% recall on all 6 visible ledger classes. Dollar figures publishable. See `docs/finding-16-ledger-mart-divergence.md`. |
| #17 | ~~P2~~ | ~~$0 dollar impact on price-less PO1 lines~~ | — | **Cleared 2026-06-16.** Synthetic corpus does not generate price-less PO1 lines; issue is theoretical for real-data engagements only. |
| #18 | P3 | Duplicate `_read_*_orders` helpers across partner generator modules | `corpus/generator/walmart.py`, `corpus/generator/unfi.py`, `corpus/generator/kehe.py` | Pure maintainability; no correctness issue |
| #19 | ~~P3~~ | ~~Duplicate `_connect()` helper~~ **Cleared 2026-12-16: tests/test_matching.py has one `_connect()`.** in `tests/test_matching.py` — identical to the module-level helper | `tests/test_matching.py` | Remove the duplicate before the test file grows further |
| L1 | Done | More than one flag per line. The cascade shows one status per line, so a planted overshipment behind a UoM flag, or a UoM error behind Ordered, Not ASN'd, shows only the earlier flag (counted invisible, named in the recall notes). Same weakness the short-pay fix worked around with a second flag. | `transforms/models/marts/int_four_way_match.sql`, `fct_exceptions.sql`, `corpus/validate.py` | Logged 2026-12-06 on owner ruling. **Done 2026-12-12: PR #4 merged (8bc7460) and production edi_marts swapped to the multi-flag build (36,006 exceptions, $4,877,038 unchanged); old marts kept as edi_marts_prev_20261212.** Rule in DECISIONS 2026-12-09. |
| #24 | ~~P2~~ | ~~Agent-native parity gaps~~ | — | **Cleared 2026-06-16.** Out of scope for v1 portfolio piece. Agent tool layer belongs in a paid engagement, not the demo. |

---

## Improvement history

Track when this project was reviewed and improved via /improve.
Each entry records what was found, what was fixed, and when to
check again.

<!-- Entries are added by /improve — don't delete this section -->

### 2026-09-23 — Audit (health check only)
- **Findings:** 2 critical, 6 important, 3 nice-to-have
- **Top concerns:** (1) `dispute_urgent` in fct_exceptions.sql is `expiry <= current_date + 7` with no lower bound, so already-expired windows get the red urgent badge and the catalog drill-down counts them as "still disputable". (2) The signed-impact fix was applied only to the hero cards: `get_callout_stats` (lifecycle.py) and the `/api/catalog/drilldown` total still `sum(dollar_impact)` raw, so over- and under-billed Shipped-Not-Invoiced amounts net against each other. The exception queue also orders by signed value, which pushes over-invoiced rows past the 200-row limit. (3) `/api/catalog/drilldown` has no upper bound on `limit`, so anyone can pull the whole 680K-row mart into the 256MB VM. Also: the test suite is red (3 test_validate unit failures since June, test_loader imports a missing `corpus.generator.generate`, test_dollar_impact_is_non_negative contradicts the signed design), fly-deploy ships every push with no test gate, and HANDOFF has no entry since 07-20 despite ~18 commits since then.
- **Action taken:** Audit only — no fixes this session (manual security/code/data pass replaced /security-review, /ce:review, data-science-reviewer)
- **Next review:** 2026-12-22

### 2026-12-16 — Improvement pass
- **Trigger:** scheduled review (/improve due batch 2026-12-16)
- **What was reviewed:** workflow files, dashboard code, dbt mart urgency column, tests, CI workflows, git history secrets (gitleaks), code review (ce-code-review report-only: 4 reviewer runs covering correctness, testing, maintainability + Python, standards + API + performance)
- **What was fixed:** dispute urgency judged at read time (no more urgent badges on expired windows, no false "still disputable"); callouts sum magnitudes; row lists rank by magnitude; catalog drill-down summary covers every matching row; stale comments removed; tests pinned per code review. 10 new tests.
- **Deferred:** CI test gate (httpx undeclared), mart dispute_urgent column (production rebuild), 375 px date bar (needs data), paging tiebreaker, expired badge on far-future windows, #14, #18.
- **Next review:** 2027-01-13

