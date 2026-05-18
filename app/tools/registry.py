from dataclasses import dataclass
from typing import Any, Callable

from app.tools import calculator, database_query, unit_converter, weather, web_search


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict
    fn: Callable[..., Any]


_TOOLS: dict[str, Tool] = {}


def _register(mod) -> None:
    tool = Tool(name=mod.NAME, description=mod.DESCRIPTION, schema=mod.SCHEMA, fn=mod.run)
    _TOOLS[tool.name] = tool


for mod in (calculator, weather, web_search, unit_converter, database_query):
    _register(mod)


def all_tools() -> list[Tool]:
    return list(_TOOLS.values())


def get(name: str) -> Tool:
    if name not in _TOOLS:
        raise KeyError(f"unknown tool '{name}'")
    return _TOOLS[name]
