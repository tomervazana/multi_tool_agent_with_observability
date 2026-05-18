"""LLM provider abstraction.

Two implementations:

- GeminiLLM: real, talks to Google AI Studio via google-genai SDK.
- FakeLLM:   scripted, used in tests so the loop can be exercised offline.

The provider abstracts a single call shape: given a list of normalized
messages plus tool schemas, return text and/or tool calls plus token usage.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class Message:
    role: str  # "system" | "user" | "assistant" | "tool"
    content: Optional[str] = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: Optional[str] = None
    tool_name: Optional[str] = None  # for role=tool


@dataclass
class LLMResponse:
    text: Optional[str]
    tool_calls: list[ToolCall]
    prompt_tokens: int
    completion_tokens: int


@dataclass
class ToolSpec:
    name: str
    description: str
    schema: dict  # JSON Schema (object with properties + required)


class LLMProvider(Protocol):
    model: str

    def chat(self, messages: list[Message], tools: list[ToolSpec]) -> LLMResponse: ...

    def ping(self) -> bool: ...


# ---------------------------------------------------------------------------
# Gemini
# ---------------------------------------------------------------------------

class GeminiLLM:
    def __init__(self, api_key: str, model: str):
        # Imported lazily so tests don't require the SDK
        from google import genai  # type: ignore
        from google.genai import types  # type: ignore
        self._genai = genai
        self._types = types
        self._api_key = api_key
        self._client: Optional[Any] = None
        self.model = model

    def _ensure_client(self):
        if self._client is None:
            if not self._api_key:
                raise RuntimeError("GEMINI_API_KEY is not set — put it in .env or env vars")
            self._client = self._genai.Client(api_key=self._api_key)
        return self._client

    # -- conversion helpers --

    def _tool_config(self, tools: list[ToolSpec]):
        decls = [
            self._types.FunctionDeclaration(
                name=t.name,
                description=t.description,
                parameters=_to_gemini_schema(t.schema),
            )
            for t in tools
        ]
        return self._types.Tool(function_declarations=decls)

    def _to_contents(self, messages: list[Message]) -> tuple[Optional[str], list]:
        system = next((m.content for m in messages if m.role == "system"), None)
        contents = []
        for m in messages:
            if m.role == "system":
                continue
            if m.role == "user":
                contents.append(self._types.Content(role="user", parts=[self._types.Part(text=m.content or "")]))
            elif m.role == "assistant":
                parts = []
                if m.content:
                    parts.append(self._types.Part(text=m.content))
                for tc in m.tool_calls:
                    parts.append(self._types.Part(function_call=self._types.FunctionCall(name=tc.name, args=tc.args)))
                if not parts:
                    parts.append(self._types.Part(text=""))
                contents.append(self._types.Content(role="model", parts=parts))
            elif m.role == "tool":
                contents.append(
                    self._types.Content(
                        role="user",
                        parts=[self._types.Part(
                            function_response=self._types.FunctionResponse(
                                name=m.tool_name or "",
                                response={"result": _coerce_tool_payload(m.content)},
                            )
                        )],
                    )
                )
        return system, contents

    def chat(self, messages: list[Message], tools: list[ToolSpec]) -> LLMResponse:
        system, contents = self._to_contents(messages)
        config = self._types.GenerateContentConfig(
            system_instruction=system,
            tools=[self._tool_config(tools)] if tools else None,
            temperature=0.2,
        )
        resp = self._ensure_client().models.generate_content(
            model=self.model,
            contents=contents,
            config=config,
        )

        text_chunks: list[str] = []
        tool_calls: list[ToolCall] = []
        candidate = (resp.candidates or [None])[0]
        if candidate and candidate.content and candidate.content.parts:
            for part in candidate.content.parts:
                if getattr(part, "text", None):
                    text_chunks.append(part.text)
                fc = getattr(part, "function_call", None)
                if fc and fc.name:
                    args = dict(fc.args) if fc.args else {}
                    tool_calls.append(ToolCall(id=f"call_{uuid.uuid4().hex[:8]}", name=fc.name, args=args))

        usage = getattr(resp, "usage_metadata", None)
        prompt_tokens = getattr(usage, "prompt_token_count", 0) or 0
        completion_tokens = getattr(usage, "candidates_token_count", 0) or 0

        return LLMResponse(
            text="".join(text_chunks).strip() or None,
            tool_calls=tool_calls,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )

    def ping(self) -> bool:
        try:
            self._ensure_client().models.generate_content(
                model=self.model,
                contents="ping",
                config=self._types.GenerateContentConfig(max_output_tokens=1, temperature=0.0),
            )
            return True
        except Exception:
            return False


def _to_gemini_schema(schema: dict) -> dict:
    """Strip JSON-schema fields Gemini doesn't accept."""
    allowed = {"type", "properties", "required", "items", "enum", "description", "format"}
    if not isinstance(schema, dict):
        return schema
    cleaned = {}
    for k, v in schema.items():
        if k not in allowed:
            continue
        if k == "properties" and isinstance(v, dict):
            cleaned[k] = {pk: _to_gemini_schema(pv) for pk, pv in v.items()}
        elif k == "items":
            cleaned[k] = _to_gemini_schema(v)
        else:
            cleaned[k] = v
    if "type" in cleaned and isinstance(cleaned["type"], str):
        cleaned["type"] = cleaned["type"].upper()  # Gemini wants OBJECT/STRING/...
    return cleaned


def _coerce_tool_payload(content: Optional[str]) -> Any:
    if content is None:
        return None
    try:
        return json.loads(content)
    except (TypeError, ValueError):
        return content


# ---------------------------------------------------------------------------
# Fake (for tests)
# ---------------------------------------------------------------------------

@dataclass
class FakeStep:
    """One scripted response from FakeLLM."""
    text: Optional[str] = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 10
    completion_tokens: int = 5


class FakeLLM:
    """Returns scripted responses in order. Test-only."""

    def __init__(self, script: list[FakeStep], model: str = "fake-model"):
        self._script = list(script)
        self._idx = 0
        self.model = model
        self.calls: list[tuple[list[Message], list[ToolSpec]]] = []

    def chat(self, messages: list[Message], tools: list[ToolSpec]) -> LLMResponse:
        self.calls.append((list(messages), list(tools)))
        if self._idx >= len(self._script):
            return LLMResponse(text="(fake out of script)", tool_calls=[], prompt_tokens=0, completion_tokens=0)
        step = self._script[self._idx]
        self._idx += 1
        return LLMResponse(
            text=step.text,
            tool_calls=list(step.tool_calls),
            prompt_tokens=step.prompt_tokens,
            completion_tokens=step.completion_tokens,
        )

    def ping(self) -> bool:
        return True


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def build_provider(provider: str, model: str, api_key: str) -> LLMProvider:
    p = (provider or "gemini").lower()
    if p == "fake":
        # Default script: emit a single text-only final answer.
        return FakeLLM(script=[FakeStep(text="ok")])
    if p == "gemini":
        return GeminiLLM(api_key=api_key, model=model)
    raise ValueError(f"unknown LLM_PROVIDER: {provider!r}")
