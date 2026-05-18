"""Unit tests for the leaf tools — no network, no LLM."""
import pytest

from app.observability.store import Store
from app.tools import calculator, database_query, unit_converter


def test_calculator_basic():
    out = calculator.run("0.17 * (250 + 80)")
    assert abs(out["value"] - 56.1) < 1e-9


def test_calculator_rejects_imports():
    with pytest.raises(ValueError):
        calculator.run("__import__('os').system('echo pwned')")


def test_unit_converter_km_to_miles():
    out = unit_converter.run(100, "km", "mile")
    assert abs(out["value"] - 62.137) < 0.01


def test_unit_converter_celsius_to_fahrenheit():
    out = unit_converter.run(100, "celsius", "fahrenheit")
    assert abs(out["value"] - 212.0) < 1e-6


def test_unit_converter_currency_usd_to_eur():
    out = unit_converter.run(100, "usd", "eur")
    # Static reference rate: 1 usd = 0.92 eur
    assert abs(out["value"] - 92.0) < 1e-6
    assert "note" in out


def test_database_query_rejects_drop():
    with pytest.raises(ValueError):
        database_query._validate("DROP TABLE products")


def test_database_query_rejects_multistatement():
    with pytest.raises(ValueError):
        database_query._validate("SELECT 1; SELECT 2")


def test_database_query_runs_select(tmp_path, monkeypatch):
    db = tmp_path / "cat.db"
    monkeypatch.setenv("DB_PATH", str(db))
    store = Store(str(db))
    store.seed_catalog_if_empty()
    out = database_query.run("SELECT COUNT(*) AS n FROM products")
    assert out["row_count"] == 1
    assert out["rows"][0]["n"] == 15
