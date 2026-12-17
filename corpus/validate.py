"""Cascade-aware validation contract for the EDI matching engine.

Given the discrepancy ledger (injector ground truth) and the populated mart
tables, validates that every injected discrepancy surfaces in the mart under
one of its expected exception classes — or is correctly classified as
expected-invisible.

The expected-surface map encodes the relationship between what the injector
plants and what the four-way match engine can detect.  Since 2026-12-09 each
line check in int_four_way_match.sql is its own flag beside the line's main
status (match_status), so a line can show several classes; before that a line
failing an earlier leg (e.g. qty_mismatch) never reached later checks (e.g.
shipped_not_invoiced).

Usage (via Makefile):
    python -m corpus.validate --ledger corpus/output/discrepancy_ledger.csv --schema edi_marts

Reports recall under the strict rule and, beside it, under the legacy
validator. The exit code follows the strict rule.

Exit codes:
    0 — all checks passed
    1 — validation failure (unmapped class, recall miss, or fatal error)
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field


# ---------------------------------------------------------------------------
# Expected-surface map — the contract
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SurfaceRule:
    """What the mart is expected to show for a given ledger class."""
    acceptable: frozenset[str]
    may_be_invisible: bool = False


EXPECTED_SURFACE: dict[str, SurfaceRule] = {
    # SNI: _bump_sn1 raises shipped qty by Δ.  |ordered − shipped| and
    # |shipped − invoiced| both become Δ.  CASE precedence: qty_mismatch
    # fires before shipped_not_invoiced when Δ > tolerance.  When Δ ≤
    # tolerance (Δ=1 on small orders), the injection is silent.
    "shipped-not-invoiced": SurfaceRule(
        acceptable=frozenset({"qty_mismatch", "shipped_not_invoiced"}),
        may_be_invisible=True,
    ),

    # Short-pay: _reduce_rmr cuts 820 RMR by $50–$500, always > $5 tolerance.
    "short-pay": SurfaceRule(
        acceptable=frozenset({"short_pay"}),
    ),

    # ASN removal: removes a 856 for a PO.  PO lines lose their ASN →
    # ordered_not_asnd.  But for Walmart's two-856 split, removing the first
    # 856 leaves the second → shipped qty drops → qty_mismatch.
    "ordered-not-asnd": SurfaceRule(
        acceptable=frozenset({"ordered_not_asnd", "qty_mismatch"}),
    ),

    # Walmart UoM: +1 each on 810 IT1, 1/case_pack of a case.  Under the
    # 0-case tolerance (2026-12-06) the 810 leg flags it as uom_mismatch;
    # under the old one-case tolerance it passed silently.  An earlier status
    # on its PO (no ASN, no invoice) can still hide it, so a PO-resolved entry
    # with no uom_mismatch row is counted invisible, as for SNI; the report
    # shows found and invisible separately at each tolerance.
    "uom-mismatch": SurfaceRule(
        acceptable=frozenset({"uom_mismatch"}),
        may_be_invisible=True,
    ),

    # Mapping drift: corrupts a 856 LIN SKU to UNKNOWN-ITEM.  The ASN line
    # joins to no PO line → the real PO line loses its ASN → surfaces as
    # ordered_not_asnd or qty_mismatch.  The mart has no mapping_drift class.
    "mapping-drift": SurfaceRule(
        acceptable=frozenset({"ordered_not_asnd", "qty_mismatch"}),
    ),

    # 852 sell-through gap: an item's 852 lines are cut by one size in 2-15%
    # (ruling 2026-12-05). Cuts at or under the 5% line are expected-invisible
    # (handled in validate(); a sub-5% gap reads as pipeline stock).
    "852-discrepancy": SurfaceRule(
        acceptable=frozenset({"852_discrepancy"}),
    ),

    # Missing 997: dropped 997 document → int_997_match detects.
    "997-missing-ack": SurfaceRule(
        acceptable=frozenset({"missing_997_ack"}),
    ),
}


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------

@dataclass
class EntryResult:
    ledger_class: str
    partner: str
    isa_control_number: str
    po_number: str | None
    expected_invisible: bool
    found_mart_classes: frozenset[str]
    passed: bool


@dataclass
class ClassRecall:
    ledger_class: str
    total: int = 0
    visible: int = 0
    invisible: int = 0
    hits: int = 0
    misses: int = 0
    found_as: dict[str, int] = field(default_factory=dict)   # mart classes a hit landed in
    hidden_behind: dict[str, int] = field(default_factory=dict)  # flags on an unflagged plant's PO
    misses_shared: int = 0   # misses whose PO also carries another planted error

    @property
    def recall(self) -> float:
        return self.hits / self.visible if self.visible else 1.0


@dataclass
class ValidationResult:
    entry_results: list[EntryResult] = field(default_factory=list)
    class_recall: dict[str, ClassRecall] = field(default_factory=dict)
    mart_class_counts: dict[str, int] = field(default_factory=dict)
    unmapped_classes: list[str] = field(default_factory=list)
    passed: bool = True


# ---------------------------------------------------------------------------
# PO resolution from ledger entries
# ---------------------------------------------------------------------------

_PO_RE = re.compile(r"ASN for PO (.+)")


def _parse_po_from_expected(value: str) -> str | None:
    m = _PO_RE.match(value)
    return m.group(1) if m else None


# ---------------------------------------------------------------------------
# Core validation (pure — no DB dependency)
# ---------------------------------------------------------------------------

def validate_legacy(
    ledger_entries: list[dict[str, str]],
    mart_rows: list[dict[str, str]],
    isa_to_po: dict[str, set[str]],
) -> ValidationResult:
    """The validator before 2026-12-04, kept so its recall can be reported
    beside the strict rule.  It is too loose to stand behind a recall figure:
    852 and 997 entries, and any entry whose ISA did not resolve, counted as
    found when ANY partner had a row of an acceptable class; and ISA control
    numbers, which recur once per generator chunk, resolved across batches.

    Args:
        ledger_entries: rows from discrepancy_ledger.csv (dict per row).
        mart_rows: rows from fct_exceptions (dict per row, needs
            partner_id, po_number, exception_class).
        isa_to_po: ISA control number -> set of po_numbers lookup (from staging or
            int_document_links).

    Returns:
        ValidationResult with per-entry results, per-class recall, and
        overall pass/fail.
    """
    result = ValidationResult()

    # --- 1. Unmapped class check (hard error) ---
    seen_classes = {e["discrepancy_class"] for e in ledger_entries}
    for cls in sorted(seen_classes):
        if cls not in EXPECTED_SURFACE:
            result.unmapped_classes.append(cls)
    if result.unmapped_classes:
        result.passed = False
        return result

    # --- 2. Build mart index: po_number → set of exception_classes ---
    mart_by_po: dict[str, set[str]] = defaultdict(set)
    partner_classes: set[str] = set()
    for row in mart_rows:
        po = row.get("po_number") or ""
        cls = row["exception_class"]
        if po:
            mart_by_po[po].add(cls)
        partner_classes.add(cls)
        result.mart_class_counts[cls] = result.mart_class_counts.get(cls, 0) + 1

    # --- 3. Initialize per-class recall trackers ---
    for cls in EXPECTED_SURFACE:
        result.class_recall[cls] = ClassRecall(ledger_class=cls)

    # --- 4. Per-entry recall ---
    for entry in ledger_entries:
        disc_class = entry["discrepancy_class"]
        rule = EXPECTED_SURFACE[disc_class]
        partner = entry.get("partner", "")
        isa = entry.get("isa_control_number", "").strip()
        cr = result.class_recall[disc_class]
        cr.total += 1

        # Resolve PO(s).
        # 997-missing-ack and 852-discrepancy mart rows always have NULL
        # po_number (document/report-level exceptions, not PO-line-level).
        # Force partner-level fallback for those classes.
        # All other classes: one ISA may cover many POs (e.g. one 820 remittance
        # via invoice_fallback covering many distributor orders), so isa_to_po
        # returns a set. Check all of them.
        _PO_SKIP_CLASSES = frozenset({"997-missing-ack", "852-discrepancy"})
        pos: set[str] = set()
        if disc_class not in _PO_SKIP_CLASSES:
            if disc_class == "ordered-not-asnd":
                single = _parse_po_from_expected(entry.get("expected_value", ""))
                if single:
                    pos = {single}
            elif isa in isa_to_po:
                pos = isa_to_po[isa]  # already a set

        # Expected-invisible with no acceptable classes (uom-mismatch)
        if rule.may_be_invisible and not rule.acceptable:
            cr.invisible += 1
            result.entry_results.append(EntryResult(
                ledger_class=disc_class, partner=partner,
                isa_control_number=isa,
                po_number=next(iter(pos)) if pos else None,
                expected_invisible=True,
                found_mart_classes=frozenset(), passed=True,
            ))
            continue

        # Find matching mart classes across all POs this ISA resolves to
        found: set[str] = set()
        for po in pos:
            if po in mart_by_po:
                found |= mart_by_po[po] & rule.acceptable
        if not found and not pos:
            # Fallback: partner-level check (852/997 or unresolved ISA)
            found = partner_classes & rule.acceptable

        first_po = next(iter(pos)) if pos else None
        if found:
            cr.visible += 1
            cr.hits += 1
            result.entry_results.append(EntryResult(
                ledger_class=disc_class, partner=partner,
                isa_control_number=isa, po_number=first_po,
                expected_invisible=False,
                found_mart_classes=frozenset(found), passed=True,
            ))
        elif rule.may_be_invisible:
            # SNI with Δ ≤ tolerance — silent injection, acceptable
            cr.invisible += 1
            result.entry_results.append(EntryResult(
                ledger_class=disc_class, partner=partner,
                isa_control_number=isa, po_number=first_po,
                expected_invisible=True,
                found_mart_classes=frozenset(), passed=True,
            ))
        else:
            cr.visible += 1
            cr.misses += 1
            result.passed = False
            result.entry_results.append(EntryResult(
                ledger_class=disc_class, partner=partner,
                isa_control_number=isa, po_number=first_po,
                expected_invisible=False,
                found_mart_classes=frozenset(), passed=False,
            ))

    return result


# ---------------------------------------------------------------------------
# Strict validation (2026-12-04 ruling): partner, order batch, PO / item
# ---------------------------------------------------------------------------

# Ledger partner name -> partner_id in the EDI tables.
PARTNER_CODES: dict[str, str] = {"walmart": "WALMARTUS", "unfi": "UNFI", "kehe": "KEHE"}

# Order the injector plants classes in within one chunk.  The ledger is written
# chunk by chunk, so a step backwards in this order starts a new batch.
_CLASS_ORDER = ["shipped-not-invoiced", "short-pay", "ordered-not-asnd", "uom-mismatch",
                "mapping-drift", "852-discrepancy", "997-missing-ack"]

_PO_CLASSES = frozenset({"shipped-not-invoiced", "short-pay", "mapping-drift"})


def assign_batches(entries: list[dict]) -> list[dict]:
    """Give each ledger entry the 0-based order batch (generator chunk) it came
    from, recovered from file order: per partner, a new batch starts when the
    class order steps backwards, or when the same class repeats with an ISA
    no higher than the last one (the ISA counter restarts every chunk). An 852
    may carry several cut lines (one entry each, same ISA, ruling 2026-12-05):
    an equal ISA there is the same document. The batch counts are checked
    against the database before matching, so a wrong split fails closed."""
    state: dict[str, tuple[int, int, int]] = {}   # partner -> (batch, class idx, isa)
    for e in entries:
        p = e["partner"]
        ci = _CLASS_ORDER.index(e["discrepancy_class"])
        isa = int(e["isa_control_number"])
        if p not in state:
            batch = 0
        else:
            batch, last_ci, last_isa = state[p]
            same_852 = e["discrepancy_class"] == "852-discrepancy" and isa == last_isa
            if ci < last_ci or (ci == last_ci and isa <= last_isa and not same_852):
                batch += 1
        state[p] = (batch, ci, isa)
        e["batch"] = batch
    return entries


def validate(
    ledger_entries: list[dict],
    mart_rows: list[dict],
    doc_index: dict[tuple[str, int, str], dict],
) -> ValidationResult:
    """A planted error counts as found only when a flagged row matches it on
    partner, order batch and PO (PO classes); partner and item (852, whose
    check runs over the whole corpus); partner, batch and acknowledged
    document (997).  Nothing falls back to a partner-level check: an entry
    that does not resolve to a PO or item is a miss.

    Args:
        ledger_entries: ledger rows, each with "batch" (see assign_batches).
        mart_rows: flagged rows with partner_id, exception_class, po_number,
            sku; missing_997_ack rows also carry batch and isa_control_number
            (the acknowledged document).
        doc_index: (partner_id, batch, isa) -> {"pos": set, "sku": str|None}.
    """
    result = ValidationResult()

    seen_classes = {e["discrepancy_class"] for e in ledger_entries}
    result.unmapped_classes = sorted(c for c in seen_classes if c not in EXPECTED_SURFACE)
    if result.unmapped_classes:
        result.passed = False
        return result

    by_po: dict[tuple[str, str], set[str]] = defaultdict(set)
    by_sku: dict[tuple[str, str], set[str]] = defaultdict(set)
    acks_missing: set[tuple[str, int, int]] = set()
    for row in mart_rows:
        cls = row["exception_class"]
        pid = row["partner_id"]
        result.mart_class_counts[cls] = result.mart_class_counts.get(cls, 0) + 1
        if cls == "missing_997_ack":
            if row.get("batch") is not None and row.get("isa_control_number"):
                acks_missing.add((pid, int(row["batch"]), int(row["isa_control_number"])))
        elif cls == "852_discrepancy":
            if row.get("sku"):
                by_sku[(pid, row["sku"])].add(cls)
        elif row.get("po_number"):
            by_po[(pid, row["po_number"])].add(cls)

    for cls in EXPECTED_SURFACE:
        result.class_recall[cls] = ClassRecall(ledger_class=cls)

    planted_on: dict[tuple[str, str], int] = defaultdict(int)   # (partner, PO) -> plants
    missed: list[tuple[str, str, set[str]]] = []                 # (class, partner, POs)
    for entry in ledger_entries:
        disc_class = entry["discrepancy_class"]
        rule = EXPECTED_SURFACE[disc_class]
        partner = entry.get("partner", "")
        pid = PARTNER_CODES.get(partner, partner)
        isa = entry.get("isa_control_number", "").strip()
        batch = int(entry["batch"])
        doc = doc_index.get((pid, batch, isa), {"pos": set(), "sku": None})
        cr = result.class_recall[disc_class]
        cr.total += 1

        pos: set[str] = set()
        found: set[str] = set()
        if rule.may_be_invisible and not rule.acceptable:
            pass
        elif disc_class == "997-missing-ack":
            # The dropped 997 is numbered one above the document it acknowledged.
            if (pid, batch, int(isa) - 1) in acks_missing:
                found = set(rule.acceptable)
        elif disc_class == "852-discrepancy":
            cut_sku, cut_pct = _852_cut(entry)
            sku = cut_sku or doc["sku"]
            if sku:
                found = by_sku.get((pid, sku), set()) & rule.acceptable
        else:
            if disc_class == "ordered-not-asnd":
                single = _parse_po_from_expected(entry.get("expected_value", ""))
                if single and single in doc["pos"]:
                    pos = {single}
            else:
                pos = set(doc["pos"])
            for po in pos:
                found |= by_po.get((pid, po), set()) & rule.acceptable

        for po in pos:
            planted_on[(pid, po)] += 1
        first_po = min(pos) if pos else None
        if rule.may_be_invisible and not rule.acceptable:
            cr.invisible += 1
            ok, invisible = True, True
        elif disc_class == "852-discrepancy" and (_852_cut(entry)[1] or 1.0) <= _852_LINE:
            # under the 5% line: cannot be told from pipeline stock, by design
            cr.invisible += 1
            ok, invisible = True, True
        elif found:
            cr.visible += 1
            cr.hits += 1
            key = " + ".join(sorted(found))
            cr.found_as[key] = cr.found_as.get(key, 0) + 1
            ok, invisible = True, False
        elif rule.may_be_invisible and pos:
            # SNI with delta at or under tolerance: silent by design.  Only an
            # entry that resolved to its PO may be excused this way.  Record
            # what the PO is flagged as instead: each line shows one status.
            cr.invisible += 1
            behind: set[str] = set()
            for po in pos:
                behind |= by_po.get((pid, po), set())
            key = " + ".join(sorted(behind))
            cr.hidden_behind[key] = cr.hidden_behind.get(key, 0) + 1
            ok, invisible = True, True
        else:
            cr.visible += 1
            cr.misses += 1
            result.passed = False
            missed.append((disc_class, pid, pos))
            ok, invisible = False, False
        result.entry_results.append(EntryResult(
            ledger_class=disc_class, partner=partner, isa_control_number=isa,
            po_number=first_po, expected_invisible=invisible,
            found_mart_classes=frozenset(found), passed=ok,
        ))

    for disc_class, pid, pos in missed:
        if any(planted_on[(pid, po)] > 1 for po in pos):
            result.class_recall[disc_class].misses_shared += 1
    return result


# ---------------------------------------------------------------------------
# Report formatting
# ---------------------------------------------------------------------------

# Why a planted class is found under a different mart class, one line each.
_FOUND_AS_WHY = {
    ("shipped-not-invoiced", "qty_mismatch"): "the quantity check runs first",
}


# The flag a planted class was hidden behind when each line showed one status.
# Since 2026-12-09 every check is its own flag, so a count here means the
# plant's own check did not fire on a PO that does carry this other flag.
_HIDDEN_BY = {
    "shipped-not-invoiced": ("uom_mismatch", "a"),
    "uom-mismatch": ("ordered_not_asnd", "an"),
}
# Why planted errors of a class are missed.
_MISS_WHY = {
    "mapping-drift": "two planted errors on one line of a split shipment",
}


def _mart_name(key: str) -> str:
    """Screen name of a mart class, or of each class in a "a + b" found-as key."""
    names = {"shipped_not_invoiced": "shipped vs. invoiced gap", "qty_mismatch": "quantity mismatch"}
    return " + ".join(names.get(c, c.replace("_", " ")) for c in key.split(" + "))


def _found_as_notes(vr: ValidationResult) -> list[str]:
    """Name the mart class a planted class was found as, when it is not its own,
    so a hit is not read as a row of the same-named mart class."""
    notes: list[str] = []
    for cls in _CLASS_ORDER:
        cr = vr.class_recall.get(cls)
        own = {"997-missing-ack": "missing_997_ack"}.get(cls, cls.replace("-", "_"))
        if not cr or not cr.found_as or set(cr.found_as) == {own}:
            continue
        top = max(cr.found_as, key=cr.found_as.get)
        parts = ", ".join(f"{n:,} as {_mart_name(k)}"
                          for k, n in sorted(cr.found_as.items(), key=lambda kv: -kv[1]))
        why = _FOUND_AS_WHY.get((cls, top))
        notes.append(f"  Note: planted {cls} errors are found as {_mart_name(top)} ({parts})"
                     + (f": {why}." if why else "."))
    for cls in _CLASS_ORDER:
        cr = vr.class_recall.get(cls)
        if not cr or not cr.hidden_behind or cls not in _HIDDEN_BY:
            continue
        hider, article = _HIDDEN_BY[cls]
        hidden = sum(n for k, n in cr.hidden_behind.items() if hider in k.split(" + "))
        rest = sum(cr.hidden_behind.values()) - hidden
        if hidden:
            notes.append(f"  Note: {hidden:,} planted {cls} errors show only "
                         f"{article} {_mart_name(hider)} flag on their PO, not their own."
                         + (f" {rest:,} more show no flag that would hide them." if rest else ""))
        else:
            notes.append(f"  Note: {rest:,} planted {cls} errors are invisible and show "
                         f"no flag that would hide them.")
    for cls in _CLASS_ORDER:
        cr = vr.class_recall.get(cls)
        if not cr or not cr.misses:
            continue
        why = _MISS_WHY.get(cls) if cr.misses_shared == cr.misses else None
        notes.append(f"  Note: {cr.misses:,} planted {cls} errors are missed ({cr.hits:,} of "
                     f"{cr.visible:,} found); {cr.misses_shared:,} of them sit on a PO that carries "
                     f"another planted error" + (f": {why}." if why else "."))
    return notes


def format_report(vr: ValidationResult) -> str:
    lines: list[str] = []
    lines.append("=" * 68)
    lines.append("  EDI Matching Engine - Validation Report")
    lines.append("=" * 68)

    if vr.unmapped_classes:
        lines.append("")
        lines.append("HARD ERROR: unmapped ledger classes (contract incomplete):")
        for cls in vr.unmapped_classes:
            lines.append(f"  - {cls}")
        lines.append("")
        lines.append("Add these classes to EXPECTED_SURFACE in corpus/validate.py")
        lines.append("before proceeding.  An unmapped class means the contract")
        lines.append("cannot verify whether that injection type is detectable.")
        return "\n".join(lines)

    # Per-class recall
    lines.append("")
    lines.append("Per-class recall:")
    lines.append(f"  {'Class':<25} {'Total':>6} {'Visible':>8} {'Invisible':>10} {'Hits':>6} {'Miss':>6} {'Recall':>8}")
    lines.append("  " + "-" * 71)
    for cls, cr in sorted(vr.class_recall.items()):
        if cr.total == 0:
            continue
        recall_str = f"{cr.recall:.0%}" if cr.visible > 0 else "n/a"
        lines.append(
            f"  {cls:<25} {cr.total:>6} {cr.visible:>8} {cr.invisible:>10} "
            f"{cr.hits:>6} {cr.misses:>6} {recall_str:>8}"
        )

    lines.extend(_found_as_notes(vr))

    # Mart class counts
    lines.append("")
    lines.append("Mart exception counts:")
    for cls, count in sorted(vr.mart_class_counts.items()):
        lines.append(f"  {cls:<25} {count:>6} rows")

    # Missed entries detail
    missed = [e for e in vr.entry_results if not e.passed]
    if missed:
        lines.append("")
        lines.append(f"RECALL FAILURES ({len(missed)} entries):")
        for e in missed[:20]:
            lines.append(
                f"  {e.ledger_class} | partner={e.partner} "
                f"ISA={e.isa_control_number} PO={e.po_number or '?'}"
            )
        if len(missed) > 20:
            lines.append(f"  ... and {len(missed) - 20} more")

    # Verdict
    lines.append("")
    lines.append("=" * 68)
    if vr.passed:
        lines.append("  PASSED - all ledger entries accounted for.")
    else:
        lines.append("  FAILED - see details above.")
    lines.append("=" * 68)

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# DB helpers (used by CLI entry point only)
# ---------------------------------------------------------------------------

_852_LINE = 0.05  # int_852_match's tolerance_852_pct default
_852_CUT = re.compile(r"sku=([^;\]]+);item_cut_pct=([0-9.]+)")


def _852_cut(entry) -> tuple[str | None, float | None]:
    """(sku, planted share) from an 852 entry's field path, if it names them."""
    m = _852_CUT.search(entry.get("field_path", ""))
    return (m.group(1), float(m.group(2))) if m else (None, None)


def summarize_852(ledger_entries, result) -> dict[str, int]:
    """Planted 852 cuts counted by item (the check's grain), not by line."""
    items: dict[tuple, dict] = {}
    for e, r in zip(ledger_entries, result.entry_results):
        if e["discrepancy_class"] != "852-discrepancy":
            continue
        sku, pct = _852_cut(e)
        if sku is None:
            continue
        it = items.setdefault((e["partner"], sku), {"pct": pct, "found": False})
        it["found"] |= bool(r.found_mart_classes)
    above = [i for i in items.values() if i["pct"] > _852_LINE]
    return {"items_cut": len(items), "above_line": len(above),
            "found": sum(i["found"] for i in above), "below_line": len(items) - len(above)}


def _connect(db_url: str):
    import psycopg2
    return psycopg2.connect(db_url, connect_timeout=10)


def _query(conn, sql: str, params=()) -> list[dict]:
    import psycopg2.extras
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, params)
        return [dict(row) for row in cur.fetchall()]


def _load_isa_to_po(conn, schema: str) -> dict[str, set[str]]:
    """Return ISA control -> set of all PO numbers it links to.

    One 820 invoice can cover many POs via invoice_fallback resolution
    (one consolidated remittance for many distributor orders), so the mapping
    is one-to-many.
    """
    rows = _query(conn, f"""
        SELECT document_reference, po_number
        FROM {schema}.int_document_links
        WHERE po_number IS NOT NULL AND po_number != ''
    """)
    lookup: dict[str, set[str]] = {}
    for row in rows:
        isa = str(row["document_reference"]).strip()
        if isa:
            lookup.setdefault(isa, set()).add(row["po_number"])
    return lookup


def _load_mart_rows(conn, schema: str) -> list[dict]:
    return _query(conn, f"""
        SELECT partner_id, po_number, exception_class
        FROM {schema}.fct_exceptions
    """)


_RAW_TABLES = ("edi_850_pos_lines", "edi_856_asn_items", "edi_810_invoice_lines",
               "edi_820_remittance_lines", "edi_852_activity_lines", "edi_997_acks")


def _batches_cte(raw: str) -> str:
    """Order batch = generator chunk: each chunk is loaded with one loaded_at."""
    loads = " union ".join(f"select partner_id, loaded_at from {raw}.{t}" for t in _RAW_TABLES)
    return f"""batches as (
        select partner_id, loaded_at,
               dense_rank() over (partition by partner_id order by loaded_at) - 1 as batch
        from ({loads}) l
    )"""


def _load_doc_index(conn, raw: str) -> dict[tuple[str, int, str], dict]:
    """(partner_id, batch, isa) -> {"pos": set of POs, "sku": line-1 852 SKU}."""
    rows = _query(conn, f"""
        with {_batches_cte(raw)},
        po_refs as (
            select partner_id, loaded_at, isa_control_number, po_number from {raw}.edi_850_pos_lines
            union select partner_id, loaded_at, isa_control_number, header_po_number from {raw}.edi_856_asn_items
            union select partner_id, loaded_at, isa_control_number, item_po_number from {raw}.edi_856_asn_items
            union select partner_id, loaded_at, isa_control_number, po_number from {raw}.edi_810_invoice_lines
            union select partner_id, loaded_at, isa_control_number, po_number from {raw}.edi_820_remittance_lines
            union select r.partner_id, r.loaded_at, r.isa_control_number, i.po_number
                  from {raw}.edi_820_remittance_lines r
                  join {raw}.edi_810_invoice_lines i
                    on i.partner_id = r.partner_id and i.loaded_at = r.loaded_at
                   and i.invoice_number = r.rmr_invoice_number
        ),
        first_852 as (
            select distinct on (partner_id, loaded_at, isa_control_number)
                   partner_id, loaded_at, isa_control_number, sku
            from {raw}.edi_852_activity_lines
            order by partner_id, loaded_at, isa_control_number, line_number::integer
        )
        select b.partner_id, b.batch, x.isa_control_number, x.po_number, null::text as sku
        from po_refs x join batches b using (partner_id, loaded_at)
        where coalesce(x.po_number, '') != ''
        union all
        select b.partner_id, b.batch, f.isa_control_number, null, f.sku
        from first_852 f join batches b using (partner_id, loaded_at)
    """)
    index: dict[tuple[str, int, str], dict] = {}
    for r in rows:
        d = index.setdefault((r["partner_id"], int(r["batch"]), str(r["isa_control_number"]).strip()),
                             {"pos": set(), "sku": None})
        if r["po_number"]:
            d["pos"].add(r["po_number"])
        if r["sku"]:
            d["sku"] = r["sku"]
    return index


def _load_db_batch_counts(conn, raw: str) -> dict[str, int]:
    rows = _query(conn, f"with {_batches_cte(raw)} "
                        "select partner_id, max(batch) + 1 as n from batches group by partner_id")
    return {r["partner_id"]: int(r["n"]) for r in rows}


def _load_strict_mart_rows(conn, schema: str, staging: str, raw: str) -> list[dict]:
    """fct_exceptions rows, with each missing_997_ack row replaced by the same
    flagged int_997_match row carrying its batch and ISA (fct_exceptions drops
    both).  Fails closed if the two counts differ or a document maps to more
    than one batch."""
    rows = _query(conn, f"""
        select partner_id, po_number, sku, exception_class,
               null::integer as batch, null::text as isa_control_number
        from {schema}.fct_exceptions where exception_class != 'missing_997_ack'
    """)
    acks = _query(conn, f"""
        with {_batches_cte(raw)},
        doc_loads as (
            select distinct partner_id, '856' as document_type, isa_control_number,
                   ship_date as doc_date, loaded_at from {staging}.stg_856_asns
            union
            select distinct partner_id, '810', isa_control_number,
                   invoice_date, loaded_at from {staging}.stg_810_invoices
        )
        select m.partner_id, null::text as po_number, null::text as sku,
               'missing_997_ack' as exception_class, b.batch, m.isa_control_number
        from {schema}.int_997_match m
        join doc_loads d using (partner_id, document_type, isa_control_number, doc_date)
        join batches b on b.partner_id = d.partner_id and b.loaded_at = d.loaded_at
        where m.ack_missing_or_late
    """)
    n_fct = _query(conn, f"select count(*) as n from {schema}.fct_exceptions "
                         "where exception_class = 'missing_997_ack'")[0]["n"]
    if len(acks) != n_fct:
        raise RuntimeError(f"missing_997_ack: {len(acks)} batch-resolved rows vs {n_fct} in "
                           "fct_exceptions; a document maps to no batch or to several")
    return rows + acks


def _read_ledger(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def format_side_by_side(old: ValidationResult, new: ValidationResult) -> str:
    lines = ["", "Recall per planted class, old validator vs strict (partner, batch, PO / item):",
             f"  {'Class':<22} {'Total':>6} | {'Old hits':>8} {'Old vis':>7} {'Old':>5} |"
             f" {'New hits':>8} {'New vis':>7} {'New':>5}",
             "  " + "-" * 78]
    for cls in _CLASS_ORDER:
        o, n = old.class_recall.get(cls), new.class_recall.get(cls)
        if not n or n.total == 0:
            continue
        fmt = lambda c: f"{c.recall:.1%}" if c.visible else "n/a"
        lines.append(f"  {cls:<22} {n.total:>6} | {o.hits:>8} {o.visible:>7} {fmt(o):>5} |"
                     f" {n.hits:>8} {n.visible:>7} {fmt(n):>5}")
    lines.extend(_found_as_notes(new))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate matching engine recall against the discrepancy ledger."
    )
    parser.add_argument("--ledger", required=True, help="Path to discrepancy_ledger.csv")
    parser.add_argument("--schema", default="edi_marts",
                        help="Schema holding fct_exceptions and int_* models (default: edi_marts)")
    parser.add_argument("--staging-schema", default="edi_staging",
                        help="Schema holding stg_* models (default: edi_staging)")
    parser.add_argument("--write-852-summary", default="",
                        help="Write the 852 item counts (for the dashboard card) as JSON here")
    parser.add_argument("--raw-schema", default="edi_raw",
                        help="Schema holding the raw EDI tables (default: edi_raw)")
    args = parser.parse_args()

    from corpus import load_dotenv
    load_dotenv()
    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url:
        print("ERROR: DATABASE_URL environment variable is not set.", file=sys.stderr)
        return 1

    ledger = _read_ledger(args.ledger)
    if not ledger:
        print("WARNING: ledger is empty - nothing to validate.")
        return 0
    assign_batches(ledger)
    print(f"  Ledger: {len(ledger)} entries from {args.ledger}")

    conn = _connect(db_url)
    try:
        db_batches = _load_db_batch_counts(conn, args.raw_schema)
        isa_to_po = _load_isa_to_po(conn, args.schema)
        legacy_rows = _load_mart_rows(conn, args.schema)
        doc_index = _load_doc_index(conn, args.raw_schema)
        strict_rows = _load_strict_mart_rows(conn, args.schema, args.staging_schema, args.raw_schema)
    finally:
        conn.close()

    ledger_batches: dict[str, int] = {}
    for e in ledger:
        pid = PARTNER_CODES.get(e["partner"], e["partner"])
        ledger_batches[pid] = max(ledger_batches.get(pid, 0), e["batch"] + 1)
    print(f"  Order batches: ledger {dict(sorted(ledger_batches.items()))}, "
          f"database {dict(sorted(db_batches.items()))}")
    if ledger_batches != db_batches:
        print("ERROR: ledger and database disagree on order batches; strict matching "
              "cannot pair entries with rows.", file=sys.stderr)
        return 1

    print(f"  Mart: {len(legacy_rows)} exception rows in {args.schema}.fct_exceptions")
    print(f"  Document index: {len(doc_index)} (partner, batch, ISA) documents")

    old = validate_legacy(ledger, legacy_rows, isa_to_po)
    new = validate(ledger, strict_rows, doc_index)
    print(format_report(new))
    print(format_side_by_side(old, new))
    s852 = summarize_852(ledger, new)
    print(f"852 cuts by item: {s852}")
    if args.write_852_summary:
        import json
        with open(args.write_852_summary, "w", encoding="utf-8") as fh:
            json.dump(s852, fh, indent=2)
            fh.write("\n")
    return 0 if new.passed else 1


if __name__ == "__main__":
    sys.exit(main())
