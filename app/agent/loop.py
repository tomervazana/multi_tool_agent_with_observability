"""The agent reasoning loop.

Hand-rolled ReAct-style loop on top of an LLMProvider. Every iteration:
- Call the LLM with the running message list + tool schemas.
- Record a `thought` trace step for any text the assistant produced.
- For each tool call: record `tool_call`, execute the tool, record `tool_result`.
- If the LLM returns text without tool calls, that text is the final answer.

The loop is provider-agnostic — Gemini and FakeLLM produce the same shape.
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Optional

from app.agent.llm import LLMProvider, Message, ToolCall, ToolSpec
from app.agent.prompts import SYSTEM_PROMPT
from app.observability.store import Store, TaskRecord, TraceStep


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def _build_tool_specs(tools) -> list[ToolSpec]:
    return [ToolSpec(name=t.name, description=t.description, schema=t.schema) for t in tools]


def _build_initial_messages(task: str, history: list[dict]) -> list[Message]:
    msgs: list[Message] = [Message(role="system", content=SYSTEM_PROMPT)]
    # Replay prior conversation turns as plain user/assistant text.
    for h in history:
        if h.get("input"):
            msgs.append(Message(role="user", content=h["input"]))
        if h.get("final_answer"):
            msgs.append(Message(role="assistant", content=h["final_answer"]))
    msgs.append(Message(role="user", content=task))
    return msgs


def run_task(
    *,
    task_input: str,
    conversation_id: Optional[str],
    llm: LLMProvider,
    store: Store,
    max_iters: int,
    tool_registry,
) -> TaskRecord:
    task_id = str(uuid.uuid4())
    started_at = _now_iso()
    start_ts = time.perf_counter()

    conv_id = store.ensure_conversation(conversation_id)
    history = store.history_for(conv_id) if conversation_id else []

    messages = _build_initial_messages(task_input, history)
    tools = list(tool_registry.all_tools())
    tool_specs = _build_tool_specs(tools)
    tools_by_name = {t.name: t for t in tools}

    trace: list[TraceStep] = []
    step_index = 0
    final_answer: Optional[str] = None
    error: Optional[str] = None
    total_prompt = 0
    total_completion = 0

    for _ in range(max_iters):
        llm_start = time.perf_counter()
        try:
            response = llm.chat(messages, tool_specs)
        except Exception as e:
            error = f"llm error: {e}"
            trace.append(TraceStep(step_index=step_index, kind="error", content=error))
            step_index += 1
            break
        llm_latency = int((time.perf_counter() - llm_start) * 1000)
        total_prompt += response.prompt_tokens
        total_completion += response.completion_tokens

        if response.text:
            trace.append(TraceStep(
                step_index=step_index,
                kind="thought" if response.tool_calls else "final",
                content=response.text,
                latency_ms=llm_latency,
                prompt_tokens=response.prompt_tokens,
                completion_tokens=response.completion_tokens,
            ))
            step_index += 1

        # Mirror assistant turn into messages so the model sees its own moves.
        messages.append(Message(
            role="assistant",
            content=response.text,
            tool_calls=response.tool_calls,
        ))

        if not response.tool_calls:
            final_answer = response.text or ""
            if not response.text:
                # No text and no tool calls — record an empty final.
                trace.append(TraceStep(step_index=step_index, kind="final", content=""))
                step_index += 1
            break

        # Execute each requested tool call sequentially.
        for tc in response.tool_calls:
            trace.append(TraceStep(
                step_index=step_index,
                kind="tool_call",
                tool_name=tc.name,
                tool_input=tc.args,
            ))
            step_index += 1

            t_start = time.perf_counter()
            try:
                tool = tools_by_name.get(tc.name)
                if tool is None:
                    raise KeyError(f"unknown tool '{tc.name}'")
                output = tool.fn(**(tc.args or {}))
                output_for_msg = json.dumps(output, default=str)
            except Exception as e:
                output = {"error": str(e)}
                output_for_msg = json.dumps(output)
            t_latency = int((time.perf_counter() - t_start) * 1000)

            trace.append(TraceStep(
                step_index=step_index,
                kind="tool_result",
                tool_name=tc.name,
                tool_output=output,
                latency_ms=t_latency,
            ))
            step_index += 1

            messages.append(Message(
                role="tool",
                content=output_for_msg,
                tool_call_id=tc.id,
                tool_name=tc.name,
            ))
    else:
        error = "max iterations exceeded without final answer"
        trace.append(TraceStep(step_index=step_index, kind="error", content=error))

    finished_at = _now_iso()
    total_latency_ms = int((time.perf_counter() - start_ts) * 1000)

    record = TaskRecord(
        id=task_id,
        conversation_id=conv_id,
        input=task_input,
        final_answer=final_answer,
        started_at=started_at,
        finished_at=finished_at,
        total_latency_ms=total_latency_ms,
        prompt_tokens=total_prompt,
        completion_tokens=total_completion,
        error=error,
        trace=trace,
    )
    store.save_task(record)
    return record
