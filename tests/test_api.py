"""End-to-end API tests via FastAPI TestClient.

We reload `app.main` per test so each one gets a fresh Store on the tmp DB path
set by the autouse conftest fixture.
"""
import importlib

from fastapi.testclient import TestClient


def _client():
    from app import main as main_mod
    importlib.reload(main_mod)
    return main_mod, TestClient(main_mod.app)


def test_health_shape():
    _, client = _client()
    r = client.get("/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    assert data["provider"] == "fake"
    assert data["llm_reachable"] is True


def test_task_round_trip():
    """POST /task then GET /tasks/{id} returns the same payload."""
    main_mod, client = _client()

    # Inject a scripted LLM so the loop produces a multi-step trace.
    from app.agent.llm import FakeLLM, FakeStep, ToolCall
    main_mod.llm = FakeLLM(script=[
        FakeStep(
            text="Computing...",
            tool_calls=[ToolCall(id="c1", name="calculator", args={"expression": "2+2"})],
        ),
        FakeStep(text="The answer is 4."),
    ])

    r = client.post("/task", json={"task": "what is 2 + 2?"})
    assert r.status_code == 200, r.text
    posted = r.json()
    assert posted["final_answer"] == "The answer is 4."
    assert posted["task_id"]
    assert posted["conversation_id"]
    kinds = [s["kind"] for s in posted["trace"]]
    assert kinds == ["thought", "tool_call", "tool_result", "final"]
    assert posted["token_usage"]["total_tokens"] > 0
    assert posted["latency_ms"] >= 0

    r2 = client.get(f"/tasks/{posted['task_id']}")
    assert r2.status_code == 200
    fetched = r2.json()
    assert fetched["task_id"] == posted["task_id"]
    assert fetched["final_answer"] == posted["final_answer"]
    assert [s["kind"] for s in fetched["trace"]] == kinds


def test_get_unknown_task_404():
    _, client = _client()
    r = client.get("/tasks/does-not-exist")
    assert r.status_code == 404


def test_multi_turn_history_passed_to_llm():
    """Second task with same conversation_id sees the first turn in its messages."""
    main_mod, client = _client()
    from app.agent.llm import FakeLLM, FakeStep
    main_mod.llm = FakeLLM(script=[
        FakeStep(text="My favorite color is blue."),
        FakeStep(text="As I said before, blue."),
    ])

    r1 = client.post("/task", json={"task": "What's your favorite color?"})
    assert r1.status_code == 200
    conv = r1.json()["conversation_id"]

    r2 = client.post("/task", json={"task": "What did you just say?", "conversation_id": conv})
    assert r2.status_code == 200
    assert "blue" in r2.json()["final_answer"].lower()

    # The second LLM call should have received the prior turn in the message list.
    second_call_messages = main_mod.llm.calls[1][0]
    serialized = " ".join((m.content or "") for m in second_call_messages)
    assert "blue" in serialized.lower()
