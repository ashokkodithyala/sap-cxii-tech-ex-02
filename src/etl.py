import argparse
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

import httpx
import pandas as pd

from src.config import settings


def _trigger_reindex() -> None:
    url = f"http://localhost:{settings.api_port}/orders/reindex"
    try:
        resp = httpx.post(url, timeout=30)
        count = resp.json().get("indexed", "?")
        print(f"  [INFO] Semantic index rebuilt — {count} orders indexed")
    except Exception:
        print("  [INFO] API server not running — index will rebuild on next server start")


DATE_FORMATS = ["%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d", "%d-%m-%Y"]


def normalize_date(value: str) -> str:
    if not value:
        return ""
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(value.strip(), fmt).strftime("%Y-%m-%d")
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
        "currency": "USD",
    }


# pandas used here for vectorized string/numeric ops — faster than clean_row() on large files
def load_csv(path: Path) -> list[dict]:
    df = pd.read_csv(path, dtype=str).fillna("")

    df["order_id"] = df["order_id"].str.strip()
    df["customer_id"] = df["customer_id"].str.strip()
    df = df[(df["order_id"] != "") & (df["customer_id"] != "")].copy()
    df = df.drop_duplicates(subset="order_id", keep="last")

    df["order_date"] = df["order_date"].apply(normalize_date)
    df["currency"] = df["currency"].str.strip().str.upper().replace("", "USD")

    # use original currency for rate lookup, then store everything as USD
    df["amount_usd"] = (
        pd.to_numeric(df["amount"], errors="coerce").fillna(0.0)
        * df["currency"].map(settings.currency_rates).fillna(1.0)
    ).round(2)
    df["currency"] = "USD"

    return df[["order_id", "customer_id", "order_date", "amount_usd", "currency"]].to_dict("records")


def archive_raw(source: Path, stamp: str) -> Path:
    settings.raw_data_dir.mkdir(parents=True, exist_ok=True)
    dest = settings.raw_data_dir / f"{stamp}_{source.name}"
    shutil.copy2(source, dest)
    return dest


def write_processed(records: list[dict], source: Path, stamp: str) -> Path:
    settings.processed_data_dir.mkdir(parents=True, exist_ok=True)
    dest = settings.processed_data_dir / f"{stamp}_{source.name}"
    pd.DataFrame(records).to_csv(dest, index=False)
    return dest


def persist_to_sqlite(records: list[dict]) -> None:
    df = pd.DataFrame(records)
    with sqlite3.connect(settings.db_path) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                customer_id TEXT,
                order_date TEXT,
                amount_usd REAL,
                currency TEXT
            )
        """)

        existing = pd.read_sql("SELECT order_id FROM orders", conn)["order_id"]
        duplicates = df[df["order_id"].isin(existing)]["order_id"].tolist()
        if duplicates:
            print(f"  [WARN] {len(duplicates)} order_id(s) already exist and will be updated: {duplicates}")

        # explicit DELETE + INSERT rather than INSERT OR REPLACE to avoid
        # silent duplicates if the table was created without a PRIMARY KEY
        order_ids = df["order_id"].tolist()
        placeholders = ",".join("?" * len(order_ids))
        conn.execute(f"DELETE FROM orders WHERE order_id IN ({placeholders})", order_ids)
        df.to_sql("orders", conn, if_exists="append", index=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the ETL pipeline for order data.")
    parser.add_argument("command", choices=["load"], help="ETL command")
    parser.add_argument("sources", type=Path, nargs="+", help="One or more source CSV files")
    args = parser.parse_args()

    if args.command == "load":
        settings.db_path.parent.mkdir(parents=True, exist_ok=True)
        # single stamp for all files so raw/processed filenames always pair up
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        total_records = 0

        for source in args.sources:
            if not source.exists():
                print(f"[SKIP] {source} — file not found")
                continue

            raw_path = archive_raw(source, stamp)
            records = load_csv(source)
            processed_path = write_processed(records, source, stamp)
            persist_to_sqlite(records)

            print(f"[{source.name}] archived  → {raw_path}")
            print(f"[{source.name}] processed → {processed_path}")
            print(f"[{source.name}] loaded {len(records)} orders into {settings.db_path}")
            total_records += len(records)

        if len(args.sources) > 1:
            print(f"\nTotal: {total_records} orders loaded from {len(args.sources)} files")

        if total_records > 0:
            _trigger_reindex()


if __name__ == "__main__":
    main()
