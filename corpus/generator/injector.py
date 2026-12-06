"""Discrepancy injector.

Takes a clean GenerateResult from a partner generator and applies the seven
discrepancy types at a configurable rate. Every injection is recorded to the
result's ledger so the matching engine can be validated against it.

Usage:
    result = WalmartGenerator().generate(orders, seed=42)
    result = Injector().inject(result, rate=0.15, seed=99)
"""
from __future__ import annotations

import random
from copy import deepcopy

from corpus.generator import GenerateResult
from corpus.generator.ledger import DiscrepancyClass, DiscrepancyEntry
from corpus.generator.x12_utils import case_pack

# The matching engine's quantity tolerance (dbt var tolerance_qty_cases,
# default 0 since 2026-12-06). A planted shipped-quantity error must exceed it.
_QTY_TOLERANCE_CASES = 0
# A planted overshipment is drawn in eaches as before 2026-12-06 (at least two
# eaches, up to a fifth of the line), then rounded up to whole cases.
_PLANT_MIN_EACHES = 2


class Injector:
    def inject(
        self,
        result: GenerateResult,
        rate: float = 0.15,
        seed: int = 0,
    ) -> GenerateResult:
        """Apply all seven discrepancy types to *result* at the given injection rate.

        Returns a new GenerateResult with modified document strings and a
        fully-populated ledger (original ledger entries are preserved).
        """
        rng = random.Random(seed)
        docs = {k: list(v) for k, v in result.documents.items()}
        ledger = result.ledger

        # Guard: track which documents have already been injected so no
        # single 856/810 receives two corruptions in the same pass.
        injected_isas: set[str] = set()

        # Build lookup tables needed across injection types
        po_price = _build_po_price_index(docs.get("850", []))
        po_to_856_idxs = _build_po_to_doc_indices(docs.get("856", []), _pos_from_856)

        # 1. shipped-not-invoiced — increase SN1 qty in selected 856s
        docs["856"] = _inject_shipped_not_invoiced(
            docs.get("856", []), rng, rate, po_price, ledger, result.partner,
            injected_isas,
        )

        # 2. short-pay — reduce RMR amount in selected 820s
        docs["820"] = _inject_short_pay(
            docs.get("820", []), rng, rate, ledger, result.partner,
        )

        # 3. ordered-not-asnd — remove ALL 856s for a selected 850's PO
        isas_856_before = {_isa_ctrl(d) for d in docs.get("856", [])}
        docs["850"], docs["856"] = _inject_ordered_not_asnd(
            docs.get("850", []), docs.get("856", []),
            rng, rate, po_price, po_to_856_idxs, ledger, result.partner,
            injected_isas,
        )

        # 4. uom-mismatch — adjust Walmart IT1 eaches by a non-case-divisible delta
        if result.partner == "walmart":
            docs["810"] = _inject_uom_mismatch(
                docs.get("810", []), rng, rate, ledger, result.partner,
                injected_isas,
            )

        # 5. mapping-drift — replace a SKU in a 856 LIN segment with an unknown code
        docs["856"] = _inject_mapping_drift(
            docs.get("856", []), rng, rate, ledger, result.partner,
            injected_isas,
        )

        # 6. 852-discrepancy — reduce ZA sell-through quantity in selected 852s
        docs["852"] = _inject_852_discrepancy(
            docs.get("852", []), rng, rate, ledger, result.partner,
        )

        # 7. 997-missing-ack — drop selected 997 documents
        # Never on an ASN that step 3 removed: nothing would be left to show
        # as unacknowledged (ruling 2026-12-05).
        removed_856 = {int(i) for i in isas_856_before - {_isa_ctrl(d) for d in docs.get("856", [])}}
        docs["997"] = _inject_997_missing_ack(
            docs.get("997", []), rng, rate, ledger, result.partner, removed_856,
        )

        return GenerateResult(partner=result.partner, documents=docs, ledger=ledger)


# ---------------------------------------------------------------------------
# Injection helpers
# ---------------------------------------------------------------------------

def _inject_shipped_not_invoiced(
    docs: list[str], rng: random.Random, rate: float,
    po_price: dict[str, float], ledger, partner: str,
    injected_isas: set[str],
) -> list[str]:
    out = []
    for doc in docs:
        isa = _isa_ctrl(doc)
        if rng.random() < rate and isa not in injected_isas:
            po = _po_from_856(doc)
            unit_price = po_price.get(po, 100.0)
            doc, delta = _bump_sn1(doc, rng)
            if delta > 0:
                injected_isas.add(isa)
                ledger.record(DiscrepancyEntry(
                    partner=partner,
                    doc_type="856",
                    isa_control_number=isa,
                    field_path="SN1.quantity",
                    expected_value=str(_get_sn1_qty(doc) - delta),
                    actual_value=str(_get_sn1_qty(doc)),
                    discrepancy_class=DiscrepancyClass.SHIPPED_NOT_INVOICED,
                    dollar_impact=round(delta * unit_price, 2),
                ))
        out.append(doc)
    return out


def _inject_short_pay(
    docs: list[str], rng: random.Random, rate: float, ledger, partner: str,
) -> list[str]:
    out = []
    for doc in docs:
        if rng.random() < rate:
            doc, delta = _reduce_rmr(doc, rng)
            if delta > 0:
                ledger.record(DiscrepancyEntry(
                    partner=partner,
                    doc_type="820",
                    isa_control_number=_isa_ctrl(doc),
                    field_path="RMR.payment_amount",
                    expected_value=str(_rmr_amount(doc) + delta),
                    actual_value=str(_rmr_amount(doc)),
                    discrepancy_class=DiscrepancyClass.SHORT_PAY,
                    dollar_impact=round(delta, 2),
                ))
        out.append(doc)
    return out


def _inject_ordered_not_asnd(
    docs_850: list[str], docs_856: list[str],
    rng: random.Random, rate: float,
    po_price: dict[str, float],
    po_to_856_idxs: dict[str, list[int]],
    ledger, partner: str,
    injected_isas: set[str],
) -> tuple[list[str], list[str]]:
    removal_idxs: set[int] = set()
    stops_removed: dict[int, list[str]] = {}  # multi-stop 856 index -> POs whose stop is cut
    for doc_850 in docs_850:
        if rng.random() < rate * 0.5:  # lower rate — removes whole documents
            po = _po_from_850(doc_850)
            if po not in po_to_856_idxs:
                continue
            idxs = po_to_856_idxs[po]
            # Skip if any of this PO's 856s were already injected
            if any(_isa_ctrl(docs_856[i]) in injected_isas for i in idxs if i not in removal_idxs):
                continue
            # Remove this PO's shipment from ALL its 856s (fixes Walmart two-856
            # split). A multi-stop 856 (KeHE) also carries a neighbouring order:
            # cut only this PO's stop, so the neighbour keeps its ASN.
            for idx in idxs:
                injected_isas.add(_isa_ctrl(docs_856[idx]))
                if len(_pos_from_856(docs_856[idx])) > 1:
                    stops_removed.setdefault(idx, []).append(po)
                else:
                    removal_idxs.add(idx)
            ordered_qty = _total_po1_qty(doc_850)
            unit_price = po_price.get(po, 100.0)
            ledger.record(DiscrepancyEntry(
                partner=partner,
                doc_type="850",
                isa_control_number=_isa_ctrl(doc_850),
                field_path="856.missing",
                expected_value=f"ASN for PO {po}",
                actual_value="none",
                discrepancy_class=DiscrepancyClass.ORDERED_NOT_ASND,
                dollar_impact=round(ordered_qty * unit_price, 2),
            ))
    for idx, pos in stops_removed.items():
        for po in pos:
            docs_856[idx] = _remove_po_stop(docs_856[idx], po)
        if not _pos_from_856(docs_856[idx]):
            removal_idxs.add(idx)
    new_856 = [doc for i, doc in enumerate(docs_856) if i not in removal_idxs]
    return docs_850, new_856


def _inject_uom_mismatch(
    docs: list[str], rng: random.Random, rate: float, ledger, partner: str,
    injected_isas: set[str],
) -> list[str]:
    """Add 1 extra each to an IT1 line so post-conversion qty diverges."""
    out = []
    for doc in docs:
        isa = _isa_ctrl(doc)
        if rng.random() < rate and isa not in injected_isas:
            doc, modified = _bump_it1_ea(doc)
            if modified:
                injected_isas.add(isa)
                ledger.record(DiscrepancyEntry(
                    partner=partner,
                    doc_type="810",
                    isa_control_number=isa,
                    field_path="IT1.quantity_ea",
                    expected_value="case-exact",
                    actual_value="off-by-1-each",
                    discrepancy_class=DiscrepancyClass.UOM_MISMATCH,
                    dollar_impact=0.0,
                ))
        out.append(doc)
    return out


def _inject_mapping_drift(
    docs: list[str], rng: random.Random, rate: float, ledger, partner: str,
    injected_isas: set[str],
) -> list[str]:
    out = []
    for doc in docs:
        isa = _isa_ctrl(doc)
        if rng.random() < rate * 0.5 and isa not in injected_isas:
            doc, replaced = _corrupt_lin_sku(doc)
            if replaced:
                injected_isas.add(isa)
                ledger.record(DiscrepancyEntry(
                    partner=partner,
                    doc_type="856",
                    isa_control_number=isa,
                    field_path="LIN.item_number",
                    expected_value="valid-sku",
                    actual_value="UNKNOWN-ITEM",
                    discrepancy_class=DiscrepancyClass.MAPPING_DRIFT,
                    dollar_impact=0.0,
                ))
        out.append(doc)
    return out


# 852 cut sizes (ruling 2026-12-05): drawn per item across this range, so some
# sit above the matching engine's 5% line and some below it.
_852_CUT_RANGE = (0.02, 0.15)


def item_cut_852(partner: str, sku: str, rate: float) -> float | None:
    """The planted 852 cut for one item, as a share of its sell-through, or None.

    Fixed per (partner, sku) and independent of the batch, so every 852 line
    for a cut item is cut by the same share and the item's lifetime gap (the
    852 check's grain) equals it.
    """
    r = random.Random(f"852-cut:{partner}:{sku}")
    if r.random() >= rate:
        return None
    return round(r.uniform(*_852_CUT_RANGE), 4)


def _inject_852_discrepancy(
    docs: list[str], rng: random.Random, rate: float, ledger, partner: str,
) -> list[str]:
    out = []
    for doc in docs:
        # The per-document draws of the old planting are still made, so the
        # shared rng reaches the 997 step in the same state: every other plant
        # is unchanged.
        if rng.random() < rate:
            rng.uniform(0.10, 0.30)
        lines = doc.split("\n")
        sku = None
        for i, seg in enumerate(lines):
            if seg.startswith("LIN*"):
                sku = seg.rstrip("~").split("*")[3]
            elif seg.startswith("ZA*") and sku:
                pct = item_cut_852(partner, sku, rate)
                f = seg.rstrip("~").split("*")
                orig = int(f[2])
                delta = round(orig * pct) if pct else 0
                if delta > 0:
                    f[2] = str(orig - delta)
                    lines[i] = "*".join(f) + "~"
                    ledger.record(DiscrepancyEntry(
                        partner=partner,
                        doc_type="852",
                        isa_control_number=_isa_ctrl(doc),
                        field_path=f"ZA.quantity_sold[sku={sku};item_cut_pct={pct:.4f}]",
                        expected_value=str(orig),
                        actual_value=str(orig - delta),
                        discrepancy_class=DiscrepancyClass.DISCREPANCY_852,
                        dollar_impact=0.0,
                    ))
                sku = None
        out.append("\n".join(lines))
    return out


def _inject_997_missing_ack(
    docs: list[str], rng: random.Random, rate: float, ledger, partner: str,
    removed_856: set[int] = frozenset(),
) -> list[str]:
    out = []
    for doc in docs:
        # draw first, so skipping a removed ASN's 997 leaves every other draw unchanged
        if rng.random() < rate * 0.5 and _acked(doc) not in {("SH", i) for i in removed_856}:
            ledger.record(DiscrepancyEntry(
                partner=partner,
                doc_type="997",
                isa_control_number=_isa_ctrl(doc),
                field_path="997.missing",
                expected_value="ACK within 48h",
                actual_value="none",
                discrepancy_class=DiscrepancyClass.MISSING_ACK_997,
                dollar_impact=0.0,
            ))
            # Drop this 997 from the corpus
            continue
        out.append(doc)
    return out


# ---------------------------------------------------------------------------
# X12 string manipulation
# ---------------------------------------------------------------------------

def _acked(doc: str) -> tuple[str, int] | None:
    """(functional id, control number) a 997 acknowledges, from its AK1."""
    for seg in doc.split("\n"):
        if seg.startswith("AK1*"):
            f = seg.rstrip("~").split("*")
            return f[1], int(f[2])
    return None


def _isa_ctrl(doc: str) -> str:
    for seg in doc.split("\n"):
        if seg.startswith("ISA*"):
            f = seg.rstrip("~").split("*")
            return f[13] if len(f) > 13 else ""
    return ""


def _po_from_850(doc: str) -> str:
    for seg in doc.split("\n"):
        if seg.startswith("BEG*"):
            return seg.rstrip("~").split("*")[3]
    return ""


def _po_from_856(doc: str) -> str:
    for seg in doc.split("\n"):
        if seg.startswith("PRF*"):
            return seg.rstrip("~").split("*")[1]
    return ""


def _pos_from_856(doc: str) -> list[str]:
    """Every PO an 856 ships (one PRF per order-level HL loop)."""
    return [seg.rstrip("~").split("*")[1] for seg in doc.split("\n") if seg.startswith("PRF*")]


def _remove_po_stop(doc: str, po: str) -> str:
    """Cut one order's stop (its O-level HL loop and items) from a multi-stop 856.

    Renumbers the remaining HL segments and their parents, and recounts CTT and SE.
    """
    segs = doc.split("\n")
    prf = segs.index(f"PRF*{po}~")
    start = prf - 1
    assert segs[start].startswith("HL*") and segs[start].rstrip("~").split("*")[3] == "O"
    end = prf + 1
    while end < len(segs) and not (
        segs[end].startswith("CTT*") or segs[end].startswith("SE*")
        or (segs[end].startswith("HL*") and segs[end].rstrip("~").split("*")[3] == "O")
    ):
        end += 1
    segs = segs[:start] + segs[end:]
    new_id: dict[str, str] = {}
    n = 0
    for i, seg in enumerate(segs):
        if seg.startswith("HL*"):
            f = seg.rstrip("~").split("*")
            n += 1
            new_id[f[1]] = str(n)
            f[1] = str(n)
            f[2] = new_id.get(f[2], f[2]) if f[2] else ""
            segs[i] = "*".join(f) + "~"
        elif seg.startswith("CTT*"):
            segs[i] = f"CTT*{n}~"
    st = next(i for i, s_ in enumerate(segs) if s_.startswith("ST*"))
    se = next(i for i, s_ in enumerate(segs) if s_.startswith("SE*"))
    f = segs[se].rstrip("~").split("*")
    f[1] = str(se - st + 1)
    segs[se] = "*".join(f) + "~"
    return "\n".join(segs)


def _build_po_price_index(docs_850: list[str]) -> dict[str, float]:
    """po_number → unit_price of the first PO1 line."""
    index: dict[str, float] = {}
    for doc in docs_850:
        po = ""
        for seg in doc.split("\n"):
            if seg.startswith("BEG*"):
                po = seg.rstrip("~").split("*")[3]
            elif seg.startswith("PO1*") and po:
                f = seg.rstrip("~").split("*")
                try:
                    index[po] = float(f[4])
                except (IndexError, ValueError):
                    pass
    return index


def _build_po_to_doc_indices(docs: list[str], key_fn) -> dict[str, list[int]]:
    """Map each key in key_fn(doc) → ALL indices in docs list carrying that key."""
    index: dict[str, list[int]] = {}
    for i, doc in enumerate(docs):
        for k in key_fn(doc):
            index.setdefault(k, []).append(i)
    return index


def _total_po1_qty(doc: str) -> int:
    total = 0
    for seg in doc.split("\n"):
        if seg.startswith("PO1*"):
            f = seg.rstrip("~").split("*")
            try:
                total += int(f[2])
            except (IndexError, ValueError):
                pass
    return total


def _bump_sn1(doc: str, rng: random.Random) -> tuple[str, int]:
    """Increase the first SN1 quantity above the quantity tolerance. Returns (doc, delta).

    SN1 quantities are whole cases. The size is drawn in eaches (at least
    _PLANT_MIN_EACHES, up to a fifth of the line's eaches) and rounded up to
    whole cases, so the bump is at least one case: above the 0-case tolerance.
    """
    lines = doc.split("\n")
    sku = None
    for i, seg in enumerate(lines):
        if seg.startswith("LIN*"):
            sku = seg.rstrip("~").split("*")[3]
        elif seg.startswith("SN1*"):
            f = seg.rstrip("~").split("*")
            try:
                orig = int(f[2])
                cp = case_pack(sku) if sku else 12
                low = _PLANT_MIN_EACHES
                delta_ea = rng.randint(low, max(low, orig * cp // 5))
                delta = -(-delta_ea // cp)
                assert delta > _QTY_TOLERANCE_CASES
                f[2] = str(orig + delta)
                lines[i] = "*".join(f) + "~"
                return "\n".join(lines), delta
            except (IndexError, ValueError):
                pass
    return doc, 0


def _get_sn1_qty(doc: str) -> int:
    for seg in doc.split("\n"):
        if seg.startswith("SN1*"):
            f = seg.rstrip("~").split("*")
            try:
                return int(f[2])
            except (IndexError, ValueError):
                pass
    return 0


def _reduce_rmr(doc: str, rng: random.Random) -> tuple[str, float]:
    """Reduce the first RMR payment amount by up to 10% (max $500). Returns (doc, delta)."""
    lines = doc.split("\n")
    for i, seg in enumerate(lines):
        if seg.startswith("RMR*"):
            f = seg.rstrip("~").split("*")
            try:
                orig = float(f[4])
                cap = min(500.0, orig * 0.1)
                delta = round(rng.uniform(min(50.0, cap), cap), 2)
                new_amt = round(orig - delta, 2)
                f[4] = f"{new_amt:.2f}"
                lines[i] = "*".join(f) + "~"
                # Also update BPR amount
                doc2 = "\n".join(lines)
                doc2 = _update_bpr_amount(doc2, new_amt)
                return doc2, delta
            except (IndexError, ValueError):
                pass
    return doc, 0.0


def _update_bpr_amount(doc: str, new_amt: float) -> str:
    lines = doc.split("\n")
    for i, seg in enumerate(lines):
        if seg.startswith("BPR*"):
            f = seg.rstrip("~").split("*")
            if len(f) > 2:
                f[2] = f"{new_amt:.2f}"
                lines[i] = "*".join(f) + "~"
                break
    return "\n".join(lines)


def _rmr_amount(doc: str) -> float:
    for seg in doc.split("\n"):
        if seg.startswith("RMR*"):
            f = seg.rstrip("~").split("*")
            try:
                return float(f[4])
            except (IndexError, ValueError):
                pass
    return 0.0


def _bump_it1_ea(doc: str) -> tuple[str, bool]:
    """Add 1 to the first IT1 quantity (in eaches) to create UoM mismatch."""
    lines = doc.split("\n")
    for i, seg in enumerate(lines):
        if seg.startswith("IT1*"):
            f = seg.rstrip("~").split("*")
            try:
                orig = int(f[2])
                f[2] = str(orig + 1)
                lines[i] = "*".join(f) + "~"
                return "\n".join(lines), True
            except (IndexError, ValueError):
                pass
    return doc, False


def _corrupt_lin_sku(doc: str) -> tuple[str, bool]:
    """Replace the first LIN item number with an unknown SKU."""
    lines = doc.split("\n")
    for i, seg in enumerate(lines):
        if seg.startswith("LIN*"):
            f = seg.rstrip("~").split("*")
            if len(f) >= 3:
                f[3] = "UNKNOWN-ITEM"
                lines[i] = "*".join(f) + "~"
                return "\n".join(lines), True
    return doc, False
