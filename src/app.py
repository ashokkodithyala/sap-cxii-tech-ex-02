from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

from src.db import OrdersDatabase
from src.embeddings import SemanticSearchIndex
from src.llm import NaturalLanguageSQLAgent

db = OrdersDatabase()
llm_agent = NaturalLanguageSQLAgent()
semantic_index = SemanticSearchIndex()


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.initialize()
    semantic_index.build_index(db.fetch_all_orders())
    yield


app = FastAPI(title="Order ETL + AI Query Service", lifespan=lifespan)


# ── Health ─────────────────────────────────────────────────────────────────────

@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}


# ── Core query endpoints (Parts 1–2) ───────────────────────────────────────────

@app.get("/orders/customer/{customer_id}")
def get_orders_by_customer(customer_id: str) -> list[dict]:
    return db.fetch_orders_for_customer(customer_id)


@app.get("/orders/stats")
def get_order_stats() -> dict:
    return db.fetch_order_stats()


@app.get("/orders/recent")
def get_recent_orders(days: int = Query(7, ge=1, le=365)) -> list[dict]:
    return db.fetch_recent_orders(days)


# ── AI endpoints (Part 4) ──────────────────────────────────────────────────────

class AskRequest(BaseModel):
    question: str


@app.post("/orders/ask")
def ask_order_question(body: AskRequest) -> dict:
    return llm_agent.answer_question(body.question)


@app.get("/orders/semantic_search")
def semantic_search(
    q: str,
    top_k: int = Query(5, ge=1, le=20),
) -> list[dict]:
    return semantic_index.search(q, top_k=top_k)
