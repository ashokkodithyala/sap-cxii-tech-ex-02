import logging
import sqlite3
from typing import Any, Literal, TypedDict

from langgraph.graph import END, StateGraph

from src.config import settings
from src.ai.prompts import LANGGRAPH_SYSTEM_PROMPT as SYSTEM_PROMPT, SCHEMA_CONTEXT

logger = logging.getLogger(__name__)

MAX_RETRIES = 2


class AgentState(TypedDict):
    question: str
    sql: str
    error: str
    rows: list[dict]
    retries: int
    trace: list[dict]


class LangGraphAgent:
    def __init__(self) -> None:
        self.schema_context = SCHEMA_CONTEXT
        self._graph = self._build_graph()

    def execute(self, question: str) -> dict:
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

    def _route(self, state: AgentState) -> Literal["retry", "end"]:
        # loop back to sql_writer only when there is an error AND retries remain
        if state.get("error") and state.get("retries", 0) <= MAX_RETRIES:
            return "retry"
        return "end"

    def _call_llm(self, user_content: str) -> str:
        try:
            import ollama
            response = ollama.chat(
                model=settings.llm_model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_content},
                ],
                options={"num_predict": 512},
            )
            return response["message"]["content"].strip()
        except Exception as exc:
            logger.error("LLM call failed: %s", exc)
            return f"-- LLM error: {exc}"
