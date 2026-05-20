import sqlite3
from dataclasses import dataclass
from pathlib import Path

from src.config import settings


@dataclass
class OrderRecord:
    order_id: str
    customer_id: str
    order_date: str
    amount_usd: float
    currency: str


def _row_to_dict(row: tuple) -> dict:
    return dict(
        order_id=row[0],
        customer_id=row[1],
        order_date=row[2],
        amount_usd=row[3],
        currency=row[4],
    )


class OrdersDatabase:
    def __init__(self) -> None:
        self.db_path: Path = settings.db_path

    def initialize(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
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
            conn.commit()

    def get_schema(self) -> dict[str, str]:
        """Return column name → SQLite type description for use in LLM prompts."""
        return {
            "order_id": "TEXT (unique order identifier)",
            "customer_id": "TEXT (alphanumeric customer ID, e.g. C001)",
            "order_date": "TEXT (ISO 8601: YYYY-MM-DD)",
            "amount_usd": "REAL (order amount converted to USD)",
            "currency": "TEXT (original currency: USD or EUR)",
        }

    def fetch_all_orders(self) -> list[dict]:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT order_id, customer_id, order_date, amount_usd, currency FROM orders"
            )
            return [_row_to_dict(r) for r in cursor.fetchall()]

    def fetch_orders_for_customer(self, customer_id: str) -> list[dict]:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT order_id, customer_id, order_date, amount_usd, currency "
                "FROM orders WHERE customer_id = ?",
                (customer_id,),
            )
            return [_row_to_dict(r) for r in cursor.fetchall()]

    def fetch_order_stats(self) -> dict:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT SUM(amount_usd), AVG(amount_usd) FROM orders")
            total, avg = cursor.fetchone()
            cursor.execute(
                "SELECT order_date, COUNT(*) FROM orders GROUP BY order_date ORDER BY order_date"
            )
            orders_per_day = {row[0]: row[1] for row in cursor.fetchall()}
        return {
            "total_revenue": total or 0.0,
            "avg_order_value": avg or 0.0,
            "orders_per_day": orders_per_day,
        }

    def fetch_recent_orders(self, days: int) -> list[dict]:
        """Return all orders whose order_date falls within the last `days` calendar days."""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT order_id, customer_id, order_date, amount_usd, currency
                FROM orders
                WHERE order_date >= date('now', ?)
                ORDER BY order_date DESC
                """,
                (f"-{days} days",),
            )
            return [_row_to_dict(r) for r in cursor.fetchall()]
