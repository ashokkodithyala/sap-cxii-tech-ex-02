"""NL→SQL agent using the Anthropic Claude API (Part 4a).

Model choice: claude-haiku-4-5 — fast, cheap, and accurate enough for
schema-constrained SQL generation; easily swapped via LLM_MODEL env var.

System prompt is included below so it can be pasted into the README.
"""
import logging
import sqlite3
from typing import Any

from fastapi import HTTPException

from src.config import settings

logger = logging.getLogger(__name__)

# ── System prompt ─────────────────────────────────────────────────────────────
# Paste this into the README under "System prompt template".
SYSTEM_PROMPT = """\
You are a SQL expert assistant. Convert the user's natural-language question
into a valid SQLite SELECT query.

Database schema — table: orders
  order_id   TEXT  — unique order identifier
  customer_id TEXT  — alphanumeric customer ID (e.g. C001)
  order_date  TEXT  — ISO 8601 date string (YYYY-MM-DD)
  amount_usd  REAL  — order amount converted to USD
  currency    TEXT  — original currency (USD or EUR)

Rules:
1. Output ONLY the raw SQL query — no markdown fences, no backticks, no prose.
2. Only SELECT statements are allowed. Never write INSERT / UPDATE / DELETE / DROP.
3. Use SQLite date functions for temporal filters, e.g.:
     WHERE order_date >= date('now', '-30 days')
4. If the question cannot be answered from the schema above, respond with exactly:
     CANNOT_ANSWER: <brief reason>
"""


class NaturalLanguageSQLAgent:
    """Converts a natural-language question to SQL, executes it, returns results.

    Implements a one-retry loop: if the generated SQL raises a runtime error,
    the error is appended to the prompt and the model is called once more.
    """

    def __init__(self) -> None:
        self.provider = settings.llm_provider
        self.model = settings.llm_model

    # ── Public API ─────────────────────────────────────────────────────────────

    def answer_question(self, question: str) -> dict[str, Any]:
        client = self._get_anthropic_client()

        # First attempt
        sql, tokens = self._call_llm(client, question)
        logger.info("ask | prompt=%r | sql=%r | tokens=%d", question, sql, tokens)

        if sql.upper().startswith("CANNOT_ANSWER:"):
            reason = sql[len("CANNOT_ANSWER:"):].strip()
            raise HTTPException(status_code=400, detail=f"Cannot answer question: {reason}")

        rows, error = self._run_sql(sql)

        if error:
            # Retry once with the error message appended
            retry_prompt = (
                f"{question}\n\n"
                f"The previous SQL was:\n{sql}\n"
                f"It produced this SQLite error:\n{error}\n"
                "Please provide a corrected SQL query."
            )
            sql, retry_tokens = self._call_llm(client, retry_prompt)
            tokens += retry_tokens
            logger.info("ask:retry | sql=%r | tokens=%d", sql, retry_tokens)
            rows, error = self._run_sql(sql)
            if error:
                raise HTTPException(
                    status_code=400,
                    detail=f"SQL execution failed after retry: {error}",
                )

        return {
            "answer": self._build_answer(rows),
            "sql_used": sql,
            "rows": rows,
        }

    # ── Private helpers ────────────────────────────────────────────────────────

    def _get_anthropic_client(self) -> Any:
        try:
            import anthropic
        except ImportError:
            raise HTTPException(
                status_code=503,
                detail="The 'anthropic' package is not installed. Run: pip install anthropic",
            )
        if not settings.anthropic_api_key:
            raise HTTPException(
                status_code=503,
                detail="ANTHROPIC_API_KEY is not set. Add it to your .env file.",
            )
        return anthropic.Anthropic(api_key=settings.anthropic_api_key)

    def _call_llm(self, client: Any, question: str) -> tuple[str, int]:
        response = client.messages.create(
            model=self.model,
            max_tokens=512,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": question}],
        )
        sql = response.content[0].text.strip()
        tokens = response.usage.input_tokens + response.usage.output_tokens
        return sql, tokens

    def _run_sql(self, sql: str) -> tuple[list[dict], str | None]:
        try:
            with sqlite3.connect(str(settings.db_path)) as conn:
                conn.row_factory = sqlite3.Row
                rows = [dict(r) for r in conn.execute(sql).fetchall()]
            return rows, None
        except Exception as exc:
            return [], str(exc)

    def _build_answer(self, rows: list[dict]) -> str:
        if not rows:
            return "No matching orders found."
        total_usd = sum(r["amount_usd"] for r in rows if "amount_usd" in r)
        count = len(rows)
        if total_usd:
            return f"Total revenue: ${total_usd:,.2f} ({count} order{'s' if count != 1 else ''})"
        return f"Found {count} result{'s' if count != 1 else ''}."

    # ── Legacy stubs (kept for backward compatibility) ────────────────────────

    def generate_sql(self, question: str, schema: dict[str, str]) -> str:
        return "SELECT * FROM orders LIMIT 1"

    def _build_prompt(self, question: str, schema: dict[str, str]) -> str:
        columns = ", ".join(f"{n} ({t})" for n, t in schema.items())
        return SYSTEM_PROMPT + f"\nSchema: orders({columns})\nQuestion: {question}\nSQL:"
