"""API endpoint tests (Parts 2 & 4).

Uses an in-memory SQLite database by overriding `settings.db_path` via
monkeypatching so tests are isolated and do not touch the real data file.
"""
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient


# ── Fixtures ───────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def tmp_db(tmp_path_factory) -> Path:
    db = tmp_path_factory.mktemp("data") / "orders.db"
    with sqlite3.connect(db) as conn:
        conn.execute(
            """CREATE TABLE orders (
                order_id TEXT PRIMARY KEY,
                customer_id TEXT,
                order_date TEXT,
                amount_usd REAL,
                currency TEXT
            )"""
        )
        conn.executemany(
            "INSERT INTO orders VALUES (?, ?, ?, ?, ?)",
            [
                ("1001", "C001", "2020-01-01", 200.0, "USD"),
                ("1002", "C001", "2020-01-02", 165.0, "EUR"),
                ("1003", "C002", "2020-01-03", 300.0, "USD"),
            ],
        )
        conn.commit()
    return db


@pytest.fixture(scope="module")
def client(tmp_db) -> TestClient:
    from src import config as cfg_module

    # Patch settings before the app is imported so all modules pick up the
    # temp db path.
    cfg_module.settings.db_path = tmp_db

    # Semantic index needs sentence-transformers; mock it so tests are fast.
    with patch("src.embeddings.SentenceTransformer") as MockST:
        mock_model = MagicMock()
        mock_model.encode.return_value = __import__("numpy").zeros((1, 384))
        MockST.return_value = mock_model

        from src.app import app

        with TestClient(app) as c:
            yield c


# ── Health ─────────────────────────────────────────────────────────────────────

def test_healthz(client: TestClient) -> None:
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


# ── /orders/customer/{customer_id} ─────────────────────────────────────────────

def test_get_orders_by_customer_found(client: TestClient) -> None:
    r = client.get("/orders/customer/C001")
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 2
    assert all(o["customer_id"] == "C001" for o in data)


def test_get_orders_by_customer_not_found(client: TestClient) -> None:
    r = client.get("/orders/customer/UNKNOWN")
    assert r.status_code == 200
    assert r.json() == []


# ── /orders/stats ──────────────────────────────────────────────────────────────

def test_get_order_stats(client: TestClient) -> None:
    r = client.get("/orders/stats")
    assert r.status_code == 200
    body = r.json()
    assert "total_revenue" in body
    assert "avg_order_value" in body
    assert "orders_per_day" in body
    assert body["total_revenue"] == pytest.approx(665.0)


# ── /orders/recent ─────────────────────────────────────────────────────────────

def test_get_recent_orders_defaults(client: TestClient) -> None:
    r = client.get("/orders/recent")
    assert r.status_code == 200
    # Historical data (2020) won't appear for "last 7 days" — list may be empty.
    assert isinstance(r.json(), list)


def test_get_recent_orders_large_window(client: TestClient) -> None:
    r = client.get("/orders/recent?days=365000")
    # days is capped at 365 by the Query validator
    assert r.status_code == 422


def test_get_recent_orders_invalid(client: TestClient) -> None:
    r = client.get("/orders/recent?days=0")
    assert r.status_code == 422


# ── /orders/ask ────────────────────────────────────────────────────────────────

def test_ask_missing_question_field(client: TestClient) -> None:
    r = client.post("/orders/ask", json={})
    assert r.status_code == 422  # Pydantic validation error (missing 'question')


def test_ask_no_api_key_returns_503(client: TestClient) -> None:
    from src import config as cfg_module
    original_key = cfg_module.settings.anthropic_api_key
    cfg_module.settings.anthropic_api_key = ""
    try:
        r = client.post("/orders/ask", json={"question": "total revenue?"})
        assert r.status_code == 503
    finally:
        cfg_module.settings.anthropic_api_key = original_key


# ── /orders/semantic_search ────────────────────────────────────────────────────

def test_semantic_search_returns_list(client: TestClient) -> None:
    r = client.get("/orders/semantic_search?q=high+value")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_semantic_search_top_k_validated(client: TestClient) -> None:
    r = client.get("/orders/semantic_search?q=test&top_k=0")
    assert r.status_code == 422
