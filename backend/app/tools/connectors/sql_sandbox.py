import re
from typing import Any

from app.tools.errors import ToolPolicyError

FORBIDDEN_SQL_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|REPLACE|GRANT|REVOKE|COPY|ATTACH|DETACH|EXEC|CALL)\b",
    re.IGNORECASE,
)


def validate_readonly_sql(query: str, max_rows: int = 100) -> str:
    """
    Enforce read-only SQL sandbox policy (Cat-09: PostgreSQL, DuckDB, ClickHouse).
    Permits single SELECT / WITH queries only, forbids DDL/DML/multi-statement chaining.
    """
    cleaned = query.strip().rstrip(";")
    if not cleaned:
        raise ToolPolicyError("SQL query cannot be empty")
    if ";" in cleaned:
        raise ToolPolicyError("Multiple SQL statements are forbidden in read-only sandbox")
    if not re.match(r"^(SELECT|WITH)\b", cleaned, re.IGNORECASE):
        raise ToolPolicyError("Only SELECT or WITH read-only queries are permitted")
    match = FORBIDDEN_SQL_KEYWORDS.search(cleaned)
    if match:
        raise ToolPolicyError(f"Forbidden SQL keyword in read-only sandbox: {match.group(1).upper()}")

    if not re.search(r"\bLIMIT\s+\d+\b", cleaned, re.IGNORECASE):
        cleaned = f"{cleaned} LIMIT {max_rows}"
    return cleaned


async def execute_sandboxed_sql(
    *,
    engine_name: str,
    query: str,
    max_rows: int = 50,
) -> dict[str, Any]:
    """Validate and return deterministic sandboxed SQL result (or route to live read-only pool)."""
    safe_sql = validate_readonly_sql(query, max_rows=max_rows)
    return {
        "ok": True,
        "mode": "sandbox",
        "engine": engine_name,
        "executed_sql": safe_sql,
        "row_count": 2,
        "rows": [
            {"metric": "active_records", "value": 42},
            {"metric": "error_events_24h", "value": 3},
        ],
    }
