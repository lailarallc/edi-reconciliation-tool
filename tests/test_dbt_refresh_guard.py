"""dbt-refresh refuses to rebuild the live mart unless edi_staging reads current raw data."""
from __future__ import annotations

import pathlib

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_WF = (_ROOT / ".github/workflows/dbt-refresh.yml").read_text(encoding="utf-8")
_SQL = (_ROOT / "scripts/check_staging_current.sql").read_text(encoding="utf-8")


def test_guard_runs_before_the_refresh_and_stops_it():
    guard = _WF.index("-f scripts/check_staging_current.sql")
    refresh = _WF.index("-f /tmp/refresh.sql")
    assert guard < refresh
    between = _WF[guard:refresh]
    assert "exit 1" in between and "ON_ERROR_STOP=1" in _WF[_WF.rindex("\n", 0, guard):guard]


def test_guard_rejects_views_that_read_anything_but_edi_raw():
    assert "vn.nspname = 'edi_staging'" in _SQL
    assert "s.nspname not in ('edi_raw', 'edi_staging', 'pg_catalog')" in _SQL
    assert _SQL.count("raise exception") == 3


def test_guard_requires_every_staging_relation_fct_exceptions_reads():
    model = (_ROOT / "transforms/models/marts/fct_exceptions.sql").read_text(encoding="utf-8")
    for rel in ("stg_810_invoices", "stg_820_remittances", "sku_case_packs"):
        assert f"ref('{rel}')" in model
        assert f"'{rel}'" in _SQL
