"""The edi_staging rebuild swaps in one transaction, keeps the old schema and runs the guard before COMMIT."""
from __future__ import annotations

import pathlib

_DIR = pathlib.Path(__file__).resolve().parents[1] / "scripts/staging_rebuild"
_SWAP = (_DIR / "swap.sql").read_text(encoding="utf-8")
_GATE = (_DIR / "gate.sql").read_text(encoding="utf-8")


def test_swap_is_one_transaction_with_the_guard_before_commit():
    assert "\\set ON_ERROR_STOP on" in _SWAP
    begin, guard, commit = _SWAP.index("begin;"), _SWAP.index("\\ir ../check_staging_current.sql"), _SWAP.index("commit;")
    assert begin < _SWAP.index("rename to edi_staging_prev_20261212") < guard < commit


def test_swap_and_rollback_drop_nothing():
    for name in ("swap.sql", "rollback.sql", "gate.sql"):
        assert "drop " not in (_DIR / name).read_text(encoding="utf-8").lower()


def test_gate_compares_every_staging_relation_both_ways():
    for rel in ("stg_850_pos", "stg_856_asns", "stg_810_invoices", "stg_820_remittances",
                "stg_852_activity", "stg_997_acks", "sku_case_packs"):
        assert f"'{rel}'" in _GATE
    assert _GATE.count("except all") == 2
