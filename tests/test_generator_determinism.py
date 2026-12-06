"""The corpus must not depend on the order rows are stored in (ruling 2026-12-05).

A gate on production caught it: the generator sorted orders by po_date only
(nearly every order shares a date) and lines and shipments not at all, so
production and a restored copy built different corpora from the same code.
The fake cursor below serves the same rows in two stored orders and applies
only the ORDER BY each query asks for, like Postgres does with ties.
"""
from __future__ import annotations

import random
import re

import pytest

from corpus.generator import base

_TABLES = {
    "raw.distributor_orders": ["order_id", "distributor_id", "po_number", "po_date", "total_units", "total_value"],
    "raw.distributor_order_lines": ["order_id", "sku", "units_ordered", "unit_price", "line_total"],
    "raw.distributor_shipments": ["shipment_id", "order_id", "ship_date", "delivery_date", "carrier", "units_shipped"],
}


def _rows():
    orders, lines, ships = [], [], []
    for i in range(1, 41):
        oid = f"DO-{i:04d}"
        date = f"2024-03-{1 + i % 3:02d}"                      # heavy ties on po_date
        orders.append({"order_id": oid, "distributor_id": "DIST-KEHE", "po_number": f"DPO-KEHE-{i:06d}",
                       "po_date": date, "total_units": 96, "total_value": 700.0 + i})
        for s, q in (("CHP-AS-001", 48), ("CHP-AS-002", 24), ("CHP-AS-003", 24)):
            lines.append({"order_id": oid, "sku": s, "units_ordered": q, "unit_price": 7.0, "line_total": 7.0 * q})
        for k in (2, 1):                                       # two shipments, stored latest first
            ships.append({"shipment_id": f"SH-{i:04d}-{k}", "order_id": oid, "ship_date": f"2024-03-{9 + k:02d}",
                          "delivery_date": f"2024-03-{12 + k:02d}", "carrier": "LTL", "units_shipped": 96 // k})
    return {"raw.distributor_orders": orders, "raw.distributor_order_lines": lines,
            "raw.distributor_shipments": ships}


class _FakeCursor:
    def __init__(self, tables):
        self.tables, self.out = tables, []

    def execute(self, sql, params):
        sql = " ".join(sql.split())
        table = re.search(r"FROM (\S+)", sql).group(1)
        cols = [c.strip().split("::")[0] for c in re.search(r"SELECT (.*?) FROM", sql).group(1).split(",")]
        rows = self.tables[table]
        m = re.search(r"WHERE (\w+) = (ANY\()?%s", sql)
        if m.group(2):
            rows = [r for r in rows if r[m.group(1)] in set(params[0])]
        else:
            rows = [r for r in rows if r[m.group(1)] == params[0]]
        order = re.search(r"ORDER BY (.*)$", sql)
        if order:
            keys = [k.strip() for k in order.group(1).split(",")]
            rows = sorted(rows, key=lambda r: tuple(r[k] for k in keys))   # stable: ties keep stored order
        self.out = [tuple(r[c] for c in cols) for r in rows]

    def fetchall(self):
        return self.out


def _generate(tables):
    from corpus.generator.injector import Injector
    from corpus.generator.partners.kehe import KeheGenerator
    orders = base._read_distributor_orders(_FakeCursor(tables), "kehe", "DIST-KEHE")
    res = Injector().inject(KeheGenerator().generate(orders, seed=42), rate=0.3, seed=42)
    return res.documents, [vars(e) for e in res.ledger.entries()]


@pytest.mark.parametrize("shuffle_seed", [1, 2, 3])
def test_corpus_and_ledger_do_not_depend_on_stored_row_order(shuffle_seed):
    stored = _rows()
    shuffled = {t: random.Random(shuffle_seed).sample(rows, len(rows)) for t, rows in stored.items()}
    assert _generate(stored) == _generate(shuffled)


def test_an_order_reads_its_earliest_shipment_first():
    orders = base._read_distributor_orders(_FakeCursor(_rows()), "kehe", "DIST-KEHE")
    assert all(o.shipments[0].ship_date <= o.shipments[-1].ship_date for o in orders)
