import json
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

SCHEMA_PATH = Path(__file__).parent / "schema.sql"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class TraceStep:
    step_index: int
    kind: str
    tool_name: Optional[str] = None
    content: Optional[str] = None
    tool_input: Optional[dict] = None
    tool_output: Optional[Any] = None
    latency_ms: Optional[int] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    created_at: str = field(default_factory=_now)


@dataclass
class TaskRecord:
    id: str
    conversation_id: str
    input: str
    final_answer: Optional[str]
    started_at: str
    finished_at: Optional[str]
    total_latency_ms: Optional[int]
    prompt_tokens: int
    completion_tokens: int
    error: Optional[str]
    trace: list[TraceStep]


class Store:
    """SQLite persistence + catalog seed. One Store per process."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_schema(self) -> None:
        ddl = SCHEMA_PATH.read_text(encoding="utf-8")
        with self._connect() as conn:
            conn.executescript(ddl)

    # ---- conversations ----
    def ensure_conversation(self, conversation_id: Optional[str]) -> str:
        cid = conversation_id or str(uuid.uuid4())
        now = _now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO conversations(id, created_at, last_used_at) VALUES(?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET last_used_at = excluded.last_used_at",
                (cid, now, now),
            )
        return cid

    def history_for(self, conversation_id: str, limit: int = 10) -> list[dict]:
        """Return prior (input, final_answer) pairs for the conversation."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT input, final_answer FROM tasks "
                "WHERE conversation_id = ? AND final_answer IS NOT NULL "
                "ORDER BY started_at ASC LIMIT ?",
                (conversation_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    # ---- tasks ----
    def save_task(self, task: TaskRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO tasks(id, conversation_id, input, final_answer, started_at, "
                "finished_at, total_latency_ms, prompt_tokens, completion_tokens, error) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    task.id, task.conversation_id, task.input, task.final_answer,
                    task.started_at, task.finished_at, task.total_latency_ms,
                    task.prompt_tokens, task.completion_tokens, task.error,
                ),
            )
            conn.executemany(
                "INSERT INTO trace_steps(task_id, step_index, kind, tool_name, content, "
                "tool_input_json, tool_output_json, latency_ms, prompt_tokens, completion_tokens, created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        task.id, s.step_index, s.kind, s.tool_name, s.content,
                        json.dumps(s.tool_input) if s.tool_input is not None else None,
                        json.dumps(s.tool_output, default=str) if s.tool_output is not None else None,
                        s.latency_ms, s.prompt_tokens, s.completion_tokens, s.created_at,
                    )
                    for s in task.trace
                ],
            )

    def get_task(self, task_id: str) -> Optional[TaskRecord]:
        with self._connect() as conn:
            t = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not t:
                return None
            steps = conn.execute(
                "SELECT * FROM trace_steps WHERE task_id = ? ORDER BY step_index",
                (task_id,),
            ).fetchall()
        trace = [
            TraceStep(
                step_index=s["step_index"],
                kind=s["kind"],
                tool_name=s["tool_name"],
                content=s["content"],
                tool_input=json.loads(s["tool_input_json"]) if s["tool_input_json"] else None,
                tool_output=json.loads(s["tool_output_json"]) if s["tool_output_json"] else None,
                latency_ms=s["latency_ms"],
                prompt_tokens=s["prompt_tokens"],
                completion_tokens=s["completion_tokens"],
                created_at=s["created_at"],
            )
            for s in steps
        ]
        return TaskRecord(
            id=t["id"],
            conversation_id=t["conversation_id"],
            input=t["input"],
            final_answer=t["final_answer"],
            started_at=t["started_at"],
            finished_at=t["finished_at"],
            total_latency_ms=t["total_latency_ms"],
            prompt_tokens=t["prompt_tokens"] or 0,
            completion_tokens=t["completion_tokens"] or 0,
            error=t["error"],
            trace=trace,
        )

    # ---- catalog seed ----
    def seed_catalog_if_empty(self) -> None:
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
            if count > 0:
                return
            from app.seed.catalog_data import PRODUCTS, ORDERS
            conn.executemany(
                "INSERT INTO products(id, name, category, price, stock) VALUES(?,?,?,?,?)",
                PRODUCTS,
            )
            conn.executemany(
                "INSERT INTO orders(id, product_id, quantity, status, created_at) VALUES(?,?,?,?,?)",
                ORDERS,
            )
