import logging
import sqlite3
from typing import Any

from fastapi import HTTPException

from src.config import settings
from src.ai.prompts import NL_TO_SQL_SYSTEM_PROMPT as SYSTEM_PROMPT

logger = logging.getLogger(__name__)


class NaturalLanguageSQLAgent:
    def __init__(self) -> None:
        self.model = settings.llm_model

    def answer_question(self, question: str) -> dict[str, Any]:
        self._check_ollama()

        sql, tokens = self._call_llm(question)
        logger.info("ask | prompt=%r | sql=%r | tokens=%d", question, sql, tokens)

        if sql.upper().startswith("CANNOT_ANSWER:"):
            reason = sql[len("CANNOT_ANSWER:"):].strip()
            raise HTTPException(status_code=400, detail=f"Cannot answer question: {reason}")

        rows, error = self._run_sql(sql)

        if error:
            retry_prompt = (
                f"{question}\n\n"
                f"The previous SQL was:\n{sql}\n"
                f"It produced this SQLite error:\n{error}\n"
                "Please provide a corrected SQL query."
            )
            sql, retry_tokens = self._call_llm(retry_prompt)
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

    def _check_ollama(self) -> None:
        try:
            import ollama  # noqa: F401
        except ImportError:
            raise HTTPException(
                status_code=503,
                detail="The 'ollama' package is not installed. Run: pip install ollama",
            )

    def _call_llm(self, question: str) -> tuple[str, int]:
        import ollama
        response = ollama.chat(
            model=self.model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": question},
            ],
            options={"num_predict": 512},
        )
        sql = response["message"]["content"].strip()
        tokens = response.get("prompt_eval_count", 0) + response.get("eval_count", 0)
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
        # individual order rows — sum the amounts
        if "amount_usd" in rows[0]:
            total = sum(r.get("amount_usd", 0) for r in rows)
            return f"{len(rows)} order(s) found, total revenue: ${total:,.2f}"
        # aggregate or other query (SELECT SUM/COUNT/AVG) — render the first row as-is
        return ", ".join(f"{k}: {v}" for k, v in rows[0].items())
