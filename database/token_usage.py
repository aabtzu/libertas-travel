"""Per-user daily token usage tracking.

Logs input/output tokens for each LLM call and aggregates daily totals
so the admin can see usage patterns and enforce per-user budgets.
"""

from __future__ import annotations

from database.connection import USE_POSTGRES, get_db

DDL_PG_CREATE_TOKEN_USAGE = """
    CREATE TABLE IF NOT EXISTS token_usage (
        id SERIAL PRIMARY KEY,
        user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
        input_tokens INTEGER NOT NULL DEFAULT 0,
        output_tokens INTEGER NOT NULL DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
"""

DDL_PG_INDEX_TOKEN_USAGE_USER_DATE = """
    CREATE INDEX IF NOT EXISTS idx_token_usage_user_date
    ON token_usage(user_id, created_at)
"""

DDL_SQLITE_CREATE_TOKEN_USAGE = """
    CREATE TABLE IF NOT EXISTS token_usage (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
        input_tokens INTEGER NOT NULL DEFAULT 0,
        output_tokens INTEGER NOT NULL DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
"""

DDL_SQLITE_INDEX_TOKEN_USAGE_USER_DATE = """
    CREATE INDEX IF NOT EXISTS idx_token_usage_user_date
    ON token_usage(user_id, created_at)
"""

_SQL_INSERT_TOKEN_USAGE_PG = """
    INSERT INTO token_usage (user_id, input_tokens, output_tokens)
    VALUES (%s, %s, %s)
"""

_SQL_INSERT_TOKEN_USAGE_SQLITE = """
    INSERT INTO token_usage (user_id, input_tokens, output_tokens)
    VALUES (?, ?, ?)
"""

_SQL_GET_DAILY_USAGE_PG = """
    SELECT
        COALESCE(SUM(input_tokens), 0) AS input_tokens,
        COALESCE(SUM(output_tokens), 0) AS output_tokens,
        COALESCE(SUM(input_tokens + output_tokens), 0) AS total_tokens
    FROM token_usage
    WHERE user_id = %s
      AND created_at >= CURRENT_DATE
"""

_SQL_GET_DAILY_USAGE_SQLITE = """
    SELECT
        COALESCE(SUM(input_tokens), 0) AS input_tokens,
        COALESCE(SUM(output_tokens), 0) AS output_tokens,
        COALESCE(SUM(input_tokens + output_tokens), 0) AS total_tokens
    FROM token_usage
    WHERE user_id = ?
      AND created_at >= date('now')
"""

_SQL_GET_ALL_USAGE_SUMMARY_PG = """
    SELECT
        u.id AS user_id,
        u.username,
        COALESCE(SUM(CASE WHEN t.created_at >= CURRENT_DATE THEN t.input_tokens ELSE 0 END), 0) AS today_input,
        COALESCE(SUM(CASE WHEN t.created_at >= CURRENT_DATE THEN t.output_tokens ELSE 0 END), 0) AS today_output,
        COALESCE(SUM(CASE WHEN t.created_at >= CURRENT_DATE THEN t.input_tokens + t.output_tokens ELSE 0 END), 0) AS today_total,
        COALESCE(SUM(t.input_tokens), 0) AS all_time_input,
        COALESCE(SUM(t.output_tokens), 0) AS all_time_output,
        COALESCE(SUM(t.input_tokens + t.output_tokens), 0) AS all_time_total
    FROM users u
    LEFT JOIN token_usage t ON t.user_id = u.id
    GROUP BY u.id, u.username
    ORDER BY today_total DESC
"""

_SQL_GET_ALL_USAGE_SUMMARY_SQLITE = """
    SELECT
        u.id AS user_id,
        u.username,
        COALESCE(SUM(CASE WHEN t.created_at >= date('now') THEN t.input_tokens ELSE 0 END), 0) AS today_input,
        COALESCE(SUM(CASE WHEN t.created_at >= date('now') THEN t.output_tokens ELSE 0 END), 0) AS today_output,
        COALESCE(SUM(CASE WHEN t.created_at >= date('now') THEN t.input_tokens + t.output_tokens ELSE 0 END), 0) AS today_total,
        COALESCE(SUM(t.input_tokens), 0) AS all_time_input,
        COALESCE(SUM(t.output_tokens), 0) AS all_time_output,
        COALESCE(SUM(t.input_tokens + t.output_tokens), 0) AS all_time_total
    FROM users u
    LEFT JOIN token_usage t ON t.user_id = u.id
    GROUP BY u.id, u.username
    ORDER BY today_total DESC
"""


def log_token_usage(user_id: int, input_tokens: int, output_tokens: int) -> None:
    """Record a single LLM call's token counts for the given user."""
    sql = _SQL_INSERT_TOKEN_USAGE_PG if USE_POSTGRES else _SQL_INSERT_TOKEN_USAGE_SQLITE
    with get_db() as conn:
        conn.cursor().execute(sql, (user_id, input_tokens, output_tokens))


def get_daily_usage(user_id: int) -> dict:
    """Return today's aggregated token counts for a user."""
    sql = _SQL_GET_DAILY_USAGE_PG if USE_POSTGRES else _SQL_GET_DAILY_USAGE_SQLITE
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (user_id,))
        row = cursor.fetchone()
        if row is None:
            return {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
        return {
            "input_tokens": row[0] if not hasattr(row, "keys") else row["input_tokens"],
            "output_tokens": row[1] if not hasattr(row, "keys") else row["output_tokens"],
            "total_tokens": row[2] if not hasattr(row, "keys") else row["total_tokens"],
        }


def get_all_usage_summary() -> list[dict]:
    """Return per-user today and all-time token totals, highest today first."""
    sql = _SQL_GET_ALL_USAGE_SUMMARY_PG if USE_POSTGRES else _SQL_GET_ALL_USAGE_SUMMARY_SQLITE
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(sql)
        rows = cursor.fetchall()
        result = []
        for row in rows:
            if hasattr(row, "keys"):
                result.append(dict(row))
            else:
                result.append(
                    {
                        "user_id": row[0],
                        "username": row[1],
                        "today_input": row[2],
                        "today_output": row[3],
                        "today_total": row[4],
                        "all_time_input": row[5],
                        "all_time_output": row[6],
                        "all_time_total": row[7],
                    }
                )
        return result
