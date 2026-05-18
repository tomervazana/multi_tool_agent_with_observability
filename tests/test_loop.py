"""Reasoning-loop tests: drive the loop with a scripted FakeLLM."""
from app.agent.llm import FakeLLM, FakeStep, ToolCall
from app.agent.loop import run_task
from app.config import load_settings
from app.observability.store import Store
from app.tools import registry as tool_registry


def _store():
    s = load_settings()
    store = Store(s.db_path)
    store.seed_catalog_if_empty()
    return store


def test_loop_uses_tool_then_finalizes():
    """LLM asks for calculator, then produces a final answer."""
    fake = FakeLLM(script=[
        FakeStep(
            text="Let me compute that.",
            tool_calls=[ToolCall(id="c1", name="calculator", args={"expression": "0.17 * (250 + 80)"})],
        ),
        FakeStep(text="The answer is 56.1."),
    ])
    record = run_task(
        task_input="What is 17% of (250 + 80)?",
        conversation_id=None,
        llm=fake,
        store=_store(),
        max_iters=4,
        tool_registry=tool_registry,
    )
    assert record.final_answer == "The answer is 56.1."
    kinds = [s.kind for s in record.trace]
    assert kinds == ["thought", "tool_call", "tool_result", "final"]
    # tool_result step carries the calculator output
    tool_result = record.trace[2]
    assert tool_result.tool_name == "calculator"
    assert abs(tool_result.tool_output["value"] - 56.1) < 1e-9
    assert record.total_latency_ms is not None and record.total_latency_ms >= 0
    assert record.prompt_tokens > 0 and record.completion_tokens > 0


def test_loop_terminates_on_max_iters():
    """If the LLM keeps asking for tool calls, the loop must bail with an error."""
    looping = [
        FakeStep(text="thinking", tool_calls=[ToolCall(id=f"c{i}", name="calculator", args={"expression": "1+1"})])
        for i in range(10)
    ]
    fake = FakeLLM(script=looping)
    record = run_task(
        task_input="loop forever",
        conversation_id=None,
        llm=fake,
        store=_store(),
        max_iters=3,
        tool_registry=tool_registry,
    )
    assert record.error and "max iterations" in record.error
    assert record.final_answer is None
    assert any(s.kind == "error" for s in record.trace)
