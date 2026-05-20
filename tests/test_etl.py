"""ETL unit tests (Part 1)."""
import csv
import tempfile
from pathlib import Path

import pytest

from src.etl import clean_row, normalize_date, convert_amount, load_csv


# ── normalize_date ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, expected", [
    ("2020-01-15", "2020-01-15"),        # already ISO
    ("01/15/2020", "2020-01-15"),        # MM/DD/YYYY
    ("2020/01/15", "2020-01-15"),        # YYYY/MM/DD
    ("15-01-2020", "2020-01-15"),        # DD-MM-YYYY
    ("", ""),                            # empty → empty string
    ("not-a-date", "not-a-date"),        # unrecognised → pass-through
])
def test_normalize_date(raw: str, expected: str) -> None:
    assert normalize_date(raw) == expected


# ── convert_amount ─────────────────────────────────────────────────────────────

def test_convert_amount_usd() -> None:
    assert convert_amount("100", "USD") == 100.0


def test_convert_amount_eur() -> None:
    assert convert_amount("100", "EUR") == 110.0


def test_convert_amount_invalid() -> None:
    assert convert_amount("abc", "USD") == 0.0


def test_convert_amount_missing() -> None:
    assert convert_amount("", "USD") == 0.0


def test_convert_amount_missing_currency_defaults_usd() -> None:
    assert convert_amount("50", "") == 50.0


# ── clean_row ──────────────────────────────────────────────────────────────────

def test_clean_row_missing_order_id() -> None:
    row = {"order_id": "", "customer_id": "C001", "order_date": "2020-01-01", "amount": "100", "currency": "USD"}
    assert clean_row(row) is None


def test_clean_row_missing_customer_id() -> None:
    row = {"order_id": "1001", "customer_id": "", "order_date": "2020-01-01", "amount": "100", "currency": "USD"}
    assert clean_row(row) is None


def test_clean_row_missing_ids() -> None:
    row = {"order_id": "", "customer_id": "", "order_date": "2020-01-01", "amount": "100", "currency": "USD"}
    assert clean_row(row) is None


def test_clean_row_normalizes_date_and_currency() -> None:
    row = {"order_id": "1001", "customer_id": "C123", "order_date": "01/02/2020", "amount": "100", "currency": "EUR"}
    cleaned = clean_row(row)
    assert cleaned is not None
    assert cleaned["order_date"] == "2020-01-02"
    assert cleaned["amount_usd"] == 110.0
    assert cleaned["currency"] == "EUR"


def test_clean_row_missing_amount_defaults_zero() -> None:
    row = {"order_id": "1002", "customer_id": "C001", "order_date": "2020-01-01", "amount": "", "currency": "USD"}
    cleaned = clean_row(row)
    assert cleaned is not None
    assert cleaned["amount_usd"] == 0.0


def test_clean_row_missing_currency_defaults_usd() -> None:
    row = {"order_id": "1003", "customer_id": "C001", "order_date": "2020-01-01", "amount": "200", "currency": ""}
    cleaned = clean_row(row)
    assert cleaned is not None
    assert cleaned["currency"] == "USD"
    assert cleaned["amount_usd"] == 200.0


# ── load_csv ───────────────────────────────────────────────────────────────────

def test_load_csv_filters_invalid_rows(tmp_path: Path) -> None:
    csv_file = tmp_path / "orders.csv"
    csv_file.write_text(
        "order_id,customer_id,order_date,amount,currency\n"
        "1001,C001,2020-01-01,100,USD\n"   # valid
        ",C002,2020-01-02,50,USD\n"         # missing order_id → dropped
        "1003,,2020-01-03,75,EUR\n"         # missing customer_id → dropped
    )
    records = load_csv(csv_file)
    assert len(records) == 1
    assert records[0]["order_id"] == "1001"
