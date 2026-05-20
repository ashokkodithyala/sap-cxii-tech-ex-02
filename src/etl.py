import argparse
import csv
import sqlite3
from datetime import datetime
from pathlib import Path

from src.config import settings


DATE_FORMATS = ["%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d", "%d-%m-%Y"]


def normalize_date(value: str) -> str:
    if not value:
        return ""
    for fmt in DATE_FORMATS:
        try:
            dt = datetime.strptime(value.strip(), fmt)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
    return value


def convert_amount(amount: str, currency: str) -> float:
    try:
        amount_value = float(amount)
    except (ValueError, TypeError):
        return 0.0
    currency_code = currency.strip().upper() if currency else settings.default_currency
    rate = settings.currency_rates.get(currency_code, settings.currency_rates[settings.default_currency])
    return round(amount_value * rate, 2)


def clean_row(row: dict) -> dict | None:
    order_id = row.get("order_id", "").strip()
    customer_id = row.get("customer_id", "").strip()
    if not order_id or not customer_id:
        return None

    order_date = normalize_date(row.get("order_date", ""))
    amount_usd = convert_amount(row.get("amount", ""), row.get("currency", "USD"))

    return {
        "order_id": order_id,
        "customer_id": customer_id,
        "order_date": order_date,
        "amount_usd": amount_usd,
        "currency": row.get("currency", "USD").upper() or "USD",
    }


def load_csv(path: Path) -> list[dict]:
    processed = []
    with path.open(newline="", encoding="utf-8") as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            cleaned = clean_row(row)
            if cleaned is not None:
                processed.append(cleaned)
    return processed


def persist_to_sqlite(records: list[dict]) -> None:
    conn = sqlite3.connect(settings.db_path)
    cursor = conn.cursor()
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS orders (
            order_id TEXT PRIMARY KEY,
            customer_id TEXT,
            order_date TEXT,
            amount_usd REAL,
            currency TEXT
        )
        """
    )
    cursor.executemany(
        "INSERT OR REPLACE INTO orders (order_id, customer_id, order_date, amount_usd, currency) VALUES (?, ?, ?, ?, ?)",
        [
            (r["order_id"], r["customer_id"], r["order_date"], r["amount_usd"], r["currency"])
            for r in records
        ],
    )
    conn.commit()
    conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the ETL pipeline for order data.")
    parser.add_argument("command", choices=["load"], help="ETL command")
    parser.add_argument("source", type=Path, help="Path to the source CSV file")
    args = parser.parse_args()

    if args.command == "load":
        records = load_csv(args.source)
        settings.processed_data_dir.mkdir(parents=True, exist_ok=True)
        settings.db_path.parent.mkdir(parents=True, exist_ok=True)
        persist_to_sqlite(records)
        print(f"Loaded {len(records)} orders into {settings.db_path}")


if __name__ == "__main__":
    main()
