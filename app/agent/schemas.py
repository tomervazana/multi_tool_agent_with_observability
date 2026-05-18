from typing import Any, Optional

from pydantic import BaseModel, Field


class TaskRequest(BaseModel):
    task: str = Field(..., min_length=1, description="Natural language task.")
    conversation_id: Optional[str] = Field(None, description="Reuse to continue a prior conversation.")


class TraceStepOut(BaseModel):
    step: int
    kind: str
    tool: Optional[str] = None
    content: Optional[str] = None
    input: Optional[dict] = None
    output: Optional[Any] = None
    latency_ms: Optional[int] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    created_at: str


class TokenUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class TaskResponse(BaseModel):
    task_id: str
    conversation_id: str
    final_answer: Optional[str]
    trace: list[TraceStepOut]
    latency_ms: Optional[int]
    token_usage: TokenUsage
    error: Optional[str] = None


class HealthResponse(BaseModel):
    status: str
    llm_reachable: bool
    model: str
    provider: str
