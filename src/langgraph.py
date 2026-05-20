"""LangGraph-based NL→SQL agent (Part 4c).

Two-node graph:
  sql_writer  → generates SQL from the question + schema (LLM node)
  sql_executor → executes the SQL; on failure routes back to sql_writer
                 (up to MAX_RETRIES times), then routes to END on success.

Graph structure:
  [START] → sql_writer → sql_executor ──(success)──→ [END]
                  ↑            │
                  └──(error)───┘  (up to MAX_RETRIES)
"""
import logging
import sqlite3
from typing import Any, Literal, TypedDict

from langgraph.graph import END, StateGraph

from src.config import settings

logger = logging.getLogger(__name__)

MAX_RETRIES = 2

SCHEMA_CONTEXT = (
    "orders("
    "order_id TEXT, "
    "customer_id TEXT, "
    "order_date TEXT (YYYY-MM-DD), "
    "amount_usd REAL, "
    "currency TEXT"
    ")"
)

SYSTEM_PROMPT = (
    "You are a SQL expert. Convert the user question into a valid SQLite SELECT query "
    f"for this schema: {SCHEMA_CONTEXT}. "
    "Output ONLY the raw SQL — no markdown, no explanation. "
    "Use date('now', '-N days') for relative date filters."
)


# ── Agent state ────────────────────────────────────────────────────────────────

class AgentState(TypedDict):
    question: str
    sql: str
    error: str
    rows: list[dict]
    retries: int
    trace: list[dict]


# ── LangGraph agent ────────────────────────────────────────────────────────────

class LangGraphAgent:
    def __init__(self) -> None:
        self.schema_context = SCHEMA_CONTEXT
        self._client: Any = None
        self._graph = self._build_graph()

    # ── Public API ─────────────────────────────────────────────────────────────

    def plan(self, question: str) -> dict[str, Any]:
        return {
            "question": question,
            "schema": self.schema_context,
            "graph": [
                {"node": "sql_writer", "type": "llm", "description": "Generates SQL from question + schema"},
                {"node": "sql_executor", "type": "executor", "description": "Runs SQL; retries on error"},
            ],
        }

    def execute(self, question: str) -> dict[str, Any]:
        initial: AgentState = {
            "question": question,
            "sql": "",
            "error": "",
            "rows": [],
            "retries": 0,
            "trace": [],
        }
        result = self._graph.invoke(initial)
        answer = (
            f"Found {len(result['rows'])} result(s)."
            if result["rows"]
            else "No results found."
        )
        return {
            "answer": answer,
            "sql_used": result["sql"],
            "rows": result["rows"],
            "trace": result["trace"],
        }

    # ── Graph definition ───────────────────────────────────────────────────────

    def _build_graph(self) -> Any:
        graph: StateGraph = StateGraph(AgentState)
        graph.add_node("sql_writer", self._sql_writer_node)
        graph.add_node("sql_executor", self._sql_executor_node)
        graph.set_entry_point("sql_writer")
        graph.add_edge("sql_writer", "sql_executor")
        graph.add_conditional_edges(
            "sql_executor",
            self._route,
            {"retry": "sql_writer", "end": END},
        )
        return graph.compile()

    # ── Nodes ──────────────────────────────────────────────────────────────────

    def _sql_writer_node(self, state: AgentState) -> AgentState:
        question = state["question"]
        error = state.get("error", "")
        retries = state.get("retries", 0)

        if error and state.get("sql"):
            user_content = (
                f"{question}\n\n"
                f"Previous SQL:\n{state['sql']}\n"
                f"Error: {error}\n"
                "Please fix the SQL."
            )
        else:
            user_content = question

        sql = self._call_llm(user_content)
        trace = list(state.get("trace", []))
        trace.append({"node": "sql_writer", "attempt": retries + 1, "sql": sql})
        logger.info("sql_writer attempt=%d sql=%r", retries + 1, sql)
        return {**state, "sql": sql, "trace": trace}

    def _sql_executor_node(self, state: AgentState) -> AgentState:
        sql = state["sql"]
        trace = list(state.get("trace", []))
        try:
            with sqlite3.connect(str(settings.db_path)) as conn:
                conn.row_factory = sqlite3.Row
                rows = [dict(r) for r in conn.execute(sql).fetchall()]
            trace.append({"node": "sql_executor", "status": "success", "rows": len(rows)})
            logger.info("sql_executor success rows=%d", len(rows))
            return {**state, "rows": rows, "error": "", "trace": trace}
        except Exception as exc:
            trace.append({"node": "sql_executor", "status": "error", "error": str(exc)})
            logger.warning("sql_executor error=%s", exc)
            return {
                **state,
                "rows": [],
                "error": str(exc),
                "retries": state.get("retries", 0) + 1,
                "trace": trace,
            }

    # ── Routing ────────────────────────────────────────────────────────────────

    def _route(self, state: AgentState) -> Literal["retry", "end"]:
        if state.get("error") and state.get("retries", 0) <= MAX_RETRIES:
            return "retry"
        return "end"

    # ── LLM call ──────────────────────────────────────────────────────────────

    def _call_llm(self, user_content: str) -> str:
        try:
            if self._client is None:
                import anthropic
                self._client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
            response = self._client.messages.create(
                model=settings.llm_model,
                max_tokens=512,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": user_content}],
            )
            return response.content[0].text.strip()
        except Exception as exc:
            logger.error("LLM call failed: %s", exc)
            return f"-- LLM error: {exc}"
