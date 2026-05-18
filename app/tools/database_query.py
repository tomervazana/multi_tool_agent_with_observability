import re
import sqlite3
from typing import Any

from app.config import load_settings

NAME = "database_query"
DESCRIPTION = (
    "Run a read-only SQL query against the product catalog (tables: products, orders). "
    "Use this to answer data questions like 'top product by revenue' or 'count orders by status'. "
    "Only SELECT statements are allowed."
)
SCHEMA = {
    "type": "object",
    "properties": {
        "sql": {
            "type": "string",
            "description": (
                "A single SELECT statement. Schema: "
                "products(id INT, name TEXT, category TEXT, price REAL, stock INT); "
                "orders(id INT, product_id INT -> products.id, quantity INT, status TEXT, created_at TEXT)."
            ),
        },
    },
    "required": ["sql"],
}

_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|replace|truncate|attach|detach|pragma|vacuum)\b",
    re.IGNORECASE,
)


def _validate(sql: str) -> str:
    stripped = sql.strip().rstrip(";").strip()
    if ";" in stripped:
        raise ValueError("only a single statement is allowed")
    if not re.match(r"^\s*(select|with)\b", stripped, re.IGNORECASE):
        raise ValueError("only SELECT/WITH queries are allowed")
    if _FORBIDDEN.search(stripped):
        raise ValueError("query contains a forbidden keyword (write/DDL)")
    return stripped


def run(sql: str) -> dict:
    safe_sql = _validate(sql)
    settings = load_settings()
    conn = sqlite3.connect(settings.db_path)
    try:
        conn.row_factory = sqlite3.Row
        cur = conn.execute(safe_sql)
        rows: list[dict[str, Any]] = [dict(r) for r in cur.fetchmany(100)]
        return {"sql": safe_sql, "row_count": len(rows), "rows": rows}
    finally:
        conn.close()
