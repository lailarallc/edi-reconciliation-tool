"""The case-pack seed matches the generator's case packs (no DB required).

int_four_way_match converts eaches to cases per SKU from
transforms/seeds/sku_case_packs.csv. The corpus generator invoices the
national mass retailer in eaches using CASE_PACK, so the two must agree or
every line of a mismatched SKU becomes a false exception.
"""
import csv

from corpus.generator.x12_utils import CASE_PACK


def _seed() -> dict[str, int]:
    with open("transforms/seeds/sku_case_packs.csv", encoding="utf-8") as f:
        return {r["sku"]: int(r["case_pack"]) for r in csv.DictReader(f)}


def test_seed_matches_generator_case_packs():
    assert _seed() == CASE_PACK


def test_seed_covers_the_non_twelve_packs():
    assert {k: v for k, v in _seed().items() if v != 12} == {k: v for k, v in CASE_PACK.items() if v != 12}
    assert len([v for v in CASE_PACK.values() if v != 12]) == 15
