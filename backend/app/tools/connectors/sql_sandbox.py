import asyncio
import importlib
import re
import sqlite3
from typing import Any

import asyncpg

from app.tools.connectors.base import ConnectorContext, http_json_request
from app.tools.errors import ToolPolicyError, TransientToolError

FORBIDDEN_SQL_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|REPLACE|GRANT|REVOKE|COPY|ATTACH|DETACH|EXEC|CALL|PRAGMA)\b",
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


def _execute_local_analytical_sql(safe_sql: str, db_path: str | None = None) -> tuple[str, list[dict[str, Any]]]:
    """Execute read-only SQL via DuckDB (if installed) or SQLite read-only analytical engine."""
    try:
        duckdb_mod = importlib.import_module("duckdb")
        con = duckdb_mod.connect(database=db_path or ":memory:", read_only=bool(db_path))
        try:
            cur = con.execute(safe_sql)
            cols = [d[0] for d in (cur.description or [])]
            rows = [dict(zip(cols, row, strict=False)) for row in cur.fetchall()]
            return "live_duckdb", rows
        finally:
            con.close()
    except ModuleNotFoundError:
        pass

    uri = f"file:{db_path}?mode=ro" if db_path else ":memory:"
    con = sqlite3.connect(uri, uri=bool(db_path))
    try:
        con.execute("PRAGMA query_only = ON;")
        cur = con.execute(safe_sql)
        cols = [d[0] for d in (cur.description or [])]
        rows = [dict(zip(cols, row, strict=False)) for row in cur.fetchall()]
        return "live_embedded_sql", rows
    finally:
        con.close()


async def execute_sandboxed_sql(
    *,
    engine_name: str,
    query: str,
    max_rows: int = 50,
    ctx: ConnectorContext | None = None,
) -> dict[str, Any]:
    """
    Validate and execute read-only SQL:
      - postgresql_pgvector: real asyncpg READ ONLY transaction when DSN/base_url is set
      - clickhouse: real ClickHouse HTTP JSON read-only query when base_url is set
      - duckdb: real DuckDB / embedded read-only SQL execution when local_sql_exec or db_path is set
      - Falls back to deterministic sandbox rows when unconfigured.
    """
    safe_sql = validate_readonly_sql(query, max_rows=max_rows)
    context = ctx or ConnectorContext(connector_id=engine_name)

    if engine_name == "duckdb" and (
        context.extra_settings.get("db_path") or context.extra_settings.get("local_sql_exec")
    ):
        db_path = context.extra_settings.get("db_path")
        mode, rows = await asyncio.to_thread(_execute_local_analytical_sql, safe_sql, db_path)
        return {
            "ok": True,
            "mode": mode,
            "engine": engine_name,
            "executed_sql": safe_sql,
            "row_count": len(rows),
            "rows": rows,
        }

    dsn = str(context.credentials.get("dsn") or context.base_url or "")
    if engine_name == "postgresql_pgvector" and dsn.startswith(("postgres://", "postgresql://")):
        try:
            conn = await asyncpg.connect(dsn, timeout=8.0)
        except Exception as exc:
            raise TransientToolError(f"PostgreSQL read-only connect failed: {exc}") from exc
        try:
            async with conn.transaction(readonly=True):
                await conn.execute("SET LOCAL statement_timeout = 5000")
                records = await conn.fetch(safe_sql)
                rows = [dict(r) for r in records]
                return {
                    "ok": True,
                    "mode": "live_postgres_readonly",
                    "engine": engine_name,
                    "executed_sql": safe_sql,
                    "row_count": len(rows),
                    "rows": rows,
                }
        finally:
            await conn.close()

    if engine_name == "clickhouse" and context.base_url:
        res = await http_json_request(
            ctx=context,
            method="GET",
            path="/",
            auth_scheme="basic",
            query_params={"query": safe_sql, "default_format": "JSON", "readonly": "1"},
        )
        rows = res.get("data", []) if isinstance(res, dict) else []
        return {
            "ok": True,
            "mode": "live_clickhouse_readonly",
            "engine": engine_name,
            "executed_sql": safe_sql,
            "row_count": len(rows),
            "rows": rows,
        }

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
