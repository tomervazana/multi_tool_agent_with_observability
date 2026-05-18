from duckduckgo_search import DDGS

NAME = "web_search"
DESCRIPTION = (
    "Search the web with DuckDuckGo and return the top result snippets. "
    "Use for questions about current events, facts, or anything outside the model's training cutoff."
)
SCHEMA = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": "The search query.",
        },
        "max_results": {
            "type": "integer",
            "description": "How many results to return (default 5, max 10).",
        },
    },
    "required": ["query"],
}


def run(query: str, max_results: int = 5) -> dict:
    max_results = max(1, min(int(max_results or 5), 10))
    with DDGS() as ddgs:
        hits = list(ddgs.text(query, max_results=max_results))
    results = [
        {"title": h.get("title", ""), "url": h.get("href", ""), "snippet": h.get("body", "")}
        for h in hits
    ]
    return {"query": query, "results": results}
