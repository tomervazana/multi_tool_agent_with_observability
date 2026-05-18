import os
import tempfile

import pytest


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    """Isolate each test: fresh SQLite DB, fake LLM, no real API key needed."""
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("GEMINI_API_KEY", "")  # ensure unused
    monkeypatch.setenv("MAX_ITERS", "6")
    yield
