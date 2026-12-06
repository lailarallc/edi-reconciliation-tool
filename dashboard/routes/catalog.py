"""Failure pattern catalog — static definitions for all 7 exception classes."""
from __future__ import annotations

from dashboard.labels import display_id, display_label

# Worked examples sit beside dollar figures, so partners (and the invoice
# numbers that embed them) show their public labels.
_RETAILER = display_label("WALMARTUS", capitalize=False)
_DIST_B = display_label("KEHE", capitalize=False)
_RETAILER_INVOICE = display_id("WMT-INV-055", "WALMARTUS")

# Each card's drill-down lists Cinderhaven dollar figures, so the partner
# pattern lists name partners by label too (capitalized for the list head).
_RETAILER_CAP = display_label("WALMARTUS")
_DIST_A_CAP = display_label("UNFI")
_DIST_B_CAP = display_label("KEHE")

_PATTERNS = [
    {
        "key":            "ordered_not_asnd",
        "label":          "Ordered, Not ASN'd",
        "tier":           "revenue",
        "documents":      "850 → (missing 856)",
        "impact_formula": "ordered_qty × unit_price",
        "dispute_window": "60 days from PO date",
        "dispute_days":   60,
        "short":          (
            "A PO line has no matching 856 ASN. "
            "Supplier did not ship — or shipped without sending an ASN. "
            "Triggers OTIF chargeback for the full line value."
        ),
        "why":            (
            "Retail OTIF programs penalize suppliers when an ASN is absent before "
            "the delivery window closes. The retailer's WMS cannot receive the shipment "
            "without an ASN, converting a potential revenue event into a chargeback."
        ),
        "partners": [
            (_RETAILER_CAP,  "ASN required before 10am on ship date; any miss is an immediate OTIF trigger"),
            (_DIST_A_CAP,     "ASN optional on promo lines but breaks inventory visibility when absent"),
            (_DIST_B_CAP,     "Multi-stop 856 with O-level HL loops; key resolution falls back to BOL"),
        ],
        "example": (
            f"PO 850-2024-001 ({_RETAILER}) — 24 cases SKU-GRANOLA-6PK @ $47.50 = $1,140\n"
            "No 856 found within the match window → ordered_not_asnd: $1,140 at risk"
        ),
    },
    {
        "key":            "shipped_not_invoiced",
        "label":          "Shipped vs. Invoiced Gap",
        "tier":           "revenue",
        "documents":      "856 ASN ↔ 810 Invoice",
        "impact_formula": "abs(shipped_qty − invoiced_qty) × unit_price",
        "dispute_window": "60 days from invoice date",
        "dispute_days":   60,
        "short":          (
            "The 856 ASN shows more units shipped than the 810 invoice covers. "
            "Revenue left uncollected — goods delivered but not billed."
        ),
        "why":            (
            "Systematic underbilling compounds into material revenue leakage. "
            "After the 60-day window, the retailer has little obligation to reconcile "
            "the gap, turning an accounting error into a permanent write-off."
        ),
        "partners": [
            (_DIST_B_CAP,  "REF*IA (internal account) on 810; missing it orphans the invoice from the PO"),
            (_DIST_A_CAP,  "Credit + rebill on 3rd order creates a temporary shipped_not_invoiced gap"),
        ],
        "example": (
            f"PO 856-2024-012 ({_DIST_B}) — 24 cases shipped\n"
            "810 invoice covers 20 cases → shipped_not_invoiced: 4 cases × $47.50 = $190 unbilled"
        ),
    },
    {
        "key":            "short_pay",
        "label":          "Short Pay",
        "tier":           "revenue",
        "documents":      "810 Invoice ↔ 820 Remittance",
        "impact_formula": "abs(invoice_amount − paid_amount)",
        "dispute_window": "30 days from payment date",
        "dispute_days":   30,
        "short":          (
            "The 820 remittance shows a payment lower than the 810 invoice. "
            "Retailer deducted from the invoice — earned or unauthorized. "
            "Shortest dispute window of any exception class."
        ),
        "why":            (
            "Short pays are the most time-sensitive exception. At 30 days from the 820 "
            "date, the dispute window is half of most chargeback windows. Unauthorized "
            "deductions not disputed within the window become permanent write-offs."
        ),
        "partners": [
            (_DIST_A_CAP,     "Every 3rd 820 omits REF*PO — invoice number is the only match key"),
            (_RETAILER_CAP,  "High deduction volume; reason codes in REF segments must be decoded before disputing"),
        ],
        "example": (
            f"810 invoice {_RETAILER_INVOICE}: $1,140.00 for 24 cases\n"
            "820 remittance: $898.50 paid\n"
            "→ short_pay: $241.50 deducted, 30-day dispute window"
        ),
    },
    {
        "key":            "uom_mismatch",
        "label":          "UoM Mismatch",
        "tier":           "revenue",
        "documents":      "850 ↔ 856 ↔ 810 (unit divergence)",
        "impact_formula": "abs(ordered − shipped or invoiced, normalized) × unit_price",
        "dispute_window": "60 days",
        "dispute_days":   60,
        "short":          (
            "The ASN (856) or the invoice (810) states quantities in a different unit "
            "from the PO (850), and after conversion to the PO's unit, using each SKU's "
            "own case pack, it disagrees with the order at all: the tolerance is 0 cases. "
            "The document counts look plausible — the units don't."
        ),
        "why":            (
            "UoM mismatches are stealth errors. Both documents may say '24' but one "
            "means cases and the other means eaches. A 12-count case pack means the "
            "retailer ordered 288 units but received 24 — a 12× gap invisible without "
            "unit normalization. "
            "Documents carry whole cases, so the check allows no gap: one each "
            "over on a 12-count case (1/12 of a case) is flagged. Under the old "
            "one-case tolerance it passed silently."
        ),
        "partners": [
            (_RETAILER_CAP,  "850 PO1 in CA (cases); 810 IT1 in EA (eaches) — eaches invoicing quirk"),
            (_DIST_A_CAP,     "SLN promo segment uses different UoM than the line item PO1"),
        ],
        "example": (
            "850 PO: 24 CA (cases) SKU-GRANOLA-6PK (case_pack = 6)\n"
            "856 IT1: 24 EA (eaches)\n"
            "Normalized: 24 cases ordered vs 4 cases shipped\n"
            "→ uom_mismatch: 20-case delta × $47.50 = $950 exposure"
        ),
    },
    {
        "key":            "qty_mismatch",
        "label":          "Quantity Mismatch",
        "tier":           "revenue",
        "documents":      "850 ↔ 856 (after UoM normalization)",
        "impact_formula": "abs(ordered_qty − shipped_qty_normalized) × unit_price",
        "dispute_window": "60 days",
        "dispute_days":   60,
        "short":          (
            "After UoM normalization, ordered and shipped quantities diverge beyond tolerance. "
            "Units agree; the supplier simply shipped a different quantity than ordered."
        ),
        "why":            (
            "Short-ships create OTIF exposure and may trigger vendor compliance chargebacks. "
            "Overshipments can result in unauthorized deductions or warehouse refusal. "
            "Distinguished from uom_mismatch: here the units agree, the quantities don't."
        ),
        "partners": [],
        "example": (
            "850 PO: 48 cases SKU-OAT-BARS-12CT\n"
            "856 ASN: 36 cases shipped (short-ship)\n"
            "→ qty_mismatch: 12-case variance × $47.50 = $570 chargeback exposure"
        ),
    },
    {
        "key":            "852_discrepancy",
        "label":          "852 Sell-Through Gap",
        "tier":           "revenue",
        "documents":      "852 Product Activity ↔ 856 shipped (lifetime, per item)",
        "impact_formula": "abs(sell_through_qty − shipped_qty) × avg(unit_price)",
        "dispute_window": "None — velocity signal",
        "dispute_days":   None,
        "short":          (
            "Distributor sell-through (852) does not reconcile with what the brand "
            "shipped to that distributor. Window: the whole corpus (Jan 2023 – Feb 2026), "
            "far longer than the four-to-six-week ordering cycle, so a bulk order and the "
            "sell-through that follows it fall in the same window. Threshold: an item is "
            "flagged only when the gap exceeds 5% of its lifetime purchases; 5% or less "
            "passes. Both were set on 2026-12-04 before any count under them was seen. "
            "Explained and unexplained (rule set 2026-12-05, before the rebuild it governs): "
            "units on order lines this tool already reports as having no ASN (a removed ASN or "
            "mapping drift) are the explained part of the gap; the rest is unexplained. An item "
            "is flagged only when the unexplained part exceeds 5% of purchases (ASN-shipped "
            "plus explained), and its dollars are the unexplained part only, since the explained "
            "part is already counted under Ordered, Not ASN'd. Limit: a gap under 5% cannot be "
            "told apart from stock still in the pipeline, so planted cuts at or under 5% (sizes "
            "are drawn between 2% and 15% per item) are expected not to surface and are counted "
            "separately (rule set 2026-12-05)."
        ),
        "why":            (
            "For brands selling through distributors, the 852 is the only visibility into "
            "what is actually moving off distributor shelves. A systematic sell-through gap "
            "signals inventory building, stockouts, or corrupted reporting — none visible "
            "without this reconciliation."
        ),
        "partners": [
            (_DIST_A_CAP,  "852 sent weekly; ASNs are event-driven — week-boundary effects"),
            (_DIST_B_CAP,  "852 aggregates multi-DC inventory; per-DC ASNs can create apparent gaps"),
        ],
        "example": (
            f"{display_label('UNFI')}, SKU-GRANOLA-6PK, Jan 2023 – Feb 2026\n"
            "856 ASNs shipped: 2,400 eaches (in cases, converted); 852 sell-through: 2,250 eaches\n"
            "→ gap 150 eaches = 6.25% of purchases > 5% → 852_discrepancy\n"
            "   (at 2,330 sold the gap is 2.9% → not flagged)"
        ),
    },
    {
        "key":            "missing_997_ack",
        "label":          "Missing 997 ACK",
        "tier":           "ops",
        "documents":      "Outbound transaction → (missing 997)",
        "impact_formula": "$0 — operational only",
        "dispute_window": "None",
        "dispute_days":   None,
        "short":          (
            "An outbound document (856 ASN, 810 invoice) was transmitted but no 997 "
            "functional acknowledgment was received within 48 hours. "
            "The document may have been dropped, rejected, or failed to reach the VAN."
        ),
        "why":            (
            "Without a 997 ACK, the supplier cannot confirm the trading partner received "
            "the document. A dropped 856 means the retailer's WMS will refuse the physical "
            "shipment at dock. A dropped 810 means the payment cycle never starts."
        ),
        "partners": [
            (_RETAILER_CAP,  "997 SLA is 24 hours; any delay triggers AS2 retransmission requirement"),
            (_DIST_A_CAP,     "997 sometimes omitted for test ISA envelopes — filter by ISA11 qualifier"),
        ],
        "example": (
            f"856 ASN sent to {_DIST_B} — ISA control 000000042\n"
            "No 997 received within 48 hours\n"
            "→ missing_997_ack (operational, $0 dollar impact)\n"
            "   Check VAN delivery logs; retransmit if no delivery confirmation"
        ),
    },
]


def get_patterns() -> list[dict]:
    return _PATTERNS
