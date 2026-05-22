from fastapi import APIRouter, Query

from src.models import AskRequest
from src.ai.nl_to_sql import NaturalLanguageSQLAgent
from src.ai.embeddings import SemanticSearchIndex
from src.ai.agent import LangGraphAgent
from src.routers.orders import db

router = APIRouter(prefix="/orders")
llm_agent = NaturalLanguageSQLAgent()
lg_agent = LangGraphAgent()
semantic_index = SemanticSearchIndex()


@router.post("/ask")
def ask_order_question(body: AskRequest) -> dict:
    return llm_agent.answer_question(body.question)


@router.post("/asklg")
def ask_order_question_lg(body: AskRequest) -> dict:
    return lg_agent.execute(body.question)


@router.get("/semantic_search")
def semantic_search(
    q: str,
    top_k: int = Query(5, ge=1, le=20),
) -> list[dict]:
    return semantic_index.search(q, top_k=top_k)


@router.post("/reindex")
def reindex() -> dict:
    orders = db.fetch_all_orders()
    semantic_index.build_index(orders)
    return {"status": "ok", "indexed": len(orders)}
