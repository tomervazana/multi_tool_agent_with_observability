import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str
    gemini_model: str
    max_iters: int
    db_path: str
    llm_provider: str


def load_settings() -> Settings:
    return Settings(
        gemini_api_key=os.environ.get("GEMINI_API_KEY", ""),
        gemini_model=os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
        max_iters=int(os.environ.get("MAX_ITERS", "8")),
        db_path=os.environ.get("DB_PATH", "./data/app.db"),
        llm_provider=os.environ.get("LLM_PROVIDER", "gemini").lower(),
    )
