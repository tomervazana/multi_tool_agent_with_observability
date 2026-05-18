from __future__ import annotations

import time
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from app.agent import loop as agent_loop
from app.agent.llm import build_provider
from app.agent.schemas import (
    HealthResponse,
    TaskRequest,
    TaskResponse,
    TokenUsage,
    TraceStepOut,
)
from app.config import load_settings
from app.observability.store import Store, TaskRecord
from app.tools import registry as tool_registry

load_dotenv()

settings = load_settings()
store = Store(settings.db_path)
store.seed_catalog_if_empty()
llm = build_provider(settings.llm_provider, settings.gemini_model, settings.gemini_api_key)

app = FastAPI(title="Multi-Tool Agent", version="1.0.0")

_static_dir = Path(__file__).parent.parent / "static"

_HEALTH_CACHE: dict = {"ts": 0.0, "ok": False}


def _record_to_response(record: TaskRecord) -> TaskResponse:
    trace = [
        TraceStepOut(
            step=s.step_index,
            kind=s.kind,
            tool=s.tool_name,
            content=s.content,
            input=s.tool_input,
            output=s.tool_output,
            latency_ms=s.latency_ms,
            prompt_tokens=s.prompt_tokens,
            completion_tokens=s.completion_tokens,
            created_at=s.created_at,
        )
        for s in record.trace
    ]
    return TaskResponse(
        task_id=record.id,
        conversation_id=record.conversation_id,
        final_answer=record.final_answer,
        trace=trace,
        latency_ms=record.total_latency_ms,
        token_usage=TokenUsage(
            prompt_tokens=record.prompt_tokens,
            completion_tokens=record.completion_tokens,
            total_tokens=record.prompt_tokens + record.completion_tokens,
        ),
        error=record.error,
    )


@app.get("/", include_in_schema=False)
def index():
    path = _static_dir / "index.html"
    if path.exists():
        return FileResponse(path)
    return {"message": "Multi-Tool Agent API. See /docs for the OpenAPI spec."}


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    now = time.time()
    if now - _HEALTH_CACHE["ts"] > 60:
        try:
            _HEALTH_CACHE["ok"] = llm.ping()
        except Exception:
            _HEALTH_CACHE["ok"] = False
        _HEALTH_CACHE["ts"] = now
    return HealthResponse(
        status="ok",
        llm_reachable=_HEALTH_CACHE["ok"],
        model=llm.model,
        provider=settings.llm_provider,
    )


@app.post("/task", response_model=TaskResponse)
def submit_task(req: TaskRequest) -> TaskResponse:
    record = agent_loop.run_task(
        task_input=req.task,
        conversation_id=req.conversation_id,
        llm=llm,
        store=store,
        max_iters=settings.max_iters,
        tool_registry=tool_registry,
    )
    return _record_to_response(record)


@app.get("/tasks/{task_id}", response_model=TaskResponse)
def get_task(task_id: str) -> TaskResponse:
    record = store.get_task(task_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"task '{task_id}' not found")
    return _record_to_response(record)
