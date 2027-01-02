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


def test_refresh_uses_the_tools_own_login_not_the_superuser():
    live = _WF[_WF.index("Rebuild mart on live db"):]
    assert "printenv EDI_WRITER_DATABASE_URL" in live
    assert '"$DBUSER" != "edi_reconciliation_tool"' in live
    for gone in ("OPERATOR_PASSWORD", "DBUSER=postgres", "printenv DATABASE_URL"):
        assert gone not in _WF


def test_login_is_masked_before_it_is_used():
    assert _WF.index("::add-mask::$DBURL") < _WF.index("DBPASS=$(url_part") < _WF.index("::add-mask::$DBPASS")
    assert _WF.index("::add-mask::$DBPASS") < _WF.index("DBUSER=$(url_part")


def test_dashboard_login_is_granted_the_new_table_before_the_swap():
    grant = _WF.index("grant select on edi_marts.fct_exceptions__fresh to edi_reconciliation_reader")
    assert _WF.index("create table edi_marts.fct_exceptions__fresh") < grant < _WF.index("drop table edi_marts.fct_exceptions;")


def test_nothing_defaults_to_the_superuser():
    assert "env_var('POSTGRES_USER')" in (_ROOT / "transforms/profiles.yml").read_text(encoding="utf-8")
    assert '"POSTGRES_USER", "postgres"' not in (_ROOT / "corpus/loader.py").read_text(encoding="utf-8")
