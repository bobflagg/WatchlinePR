"""The research agent's real backends (specs/research-agent.md): Tavily for search and page text, Claude for the agent and the judge.

Keys come from the environment (.env): TAVILY_API_KEY, ANTHROPIC_API_KEY. Models: RESEARCH_MODEL (the agent) and JUDGE_MODEL
(the claim judge), each defaulting to the report writer's model. Nothing here prints or stores a key, and error messages carry
a status code and never a request. Tests inject `post` and `client`, so no test touches the network.
"""

from __future__ import annotations

import os
from typing import Any, Callable

from watchline.pr.report_writer import LLM, MODEL
from watchline.pr.research_agent import Hit, Refused

TAVILY = "https://api.tavily.com"
RESULTS = 6
TIMEOUT = 60
Post = Callable[[str, dict[str, Any]], dict[str, Any]]


class HttpError(RuntimeError):
    """Tavily answered with an error status."""

    def __init__(self, status: int):
        super().__init__(f"Tavily answered HTTP {status}")
        self.status = status


PAGE_REJECTED = (400, 404, 413, 415, 422)   # Tavily could not take this one URL; other errors (key, quota, outage) stay failures


def _http_post(key: str) -> Post:
    def post(path: str, body: dict[str, Any]) -> dict[str, Any]:
        import httpx

        r = httpx.post(f"{TAVILY}{path}", json=body, headers={"Authorization": f"Bearer {key}"}, timeout=TIMEOUT)
        if r.status_code >= 400:
            raise HttpError(r.status_code)
        return r.json()

    return post


class TavilyTools:
    """`search` and `fetch` for the agent. Search takes optional include_domains; fetch is Tavily extract on one URL."""

    def __init__(self, post: Post):
        self._post = post

    def search(self, query: str, domains: tuple[str, ...] = ()) -> list[Hit]:
        body: dict[str, Any] = {"query": query, "max_results": RESULTS, "search_depth": "basic"}
        if domains:
            body["include_domains"] = list(domains)
        data = self._post("/search", body)
        return [Hit(str(r.get("title") or ""), str(r["url"]), str(r.get("content") or "")) for r in data.get("results", []) if r.get("url")]

    def fetch(self, url: str) -> str:
        try:
            data = self._post("/extract", {"urls": [url], "extract_depth": "basic"})
        except HttpError as e:
            if e.status in PAGE_REJECTED:
                raise Refused(f"the page could not be read (Tavily answered HTTP {e.status})") from e
            raise
        for r in data.get("results", []):
            if r.get("url") == url or len(data.get("results", [])) == 1:
                text = str(r.get("raw_content") or "")
                if text.strip():
                    return text
        failed = next((f for f in data.get("failed_results", []) if f.get("url") == url), None)
        raise Refused(str((failed or {}).get("error") or "the page could not be read"))


def tavily_tools() -> TavilyTools | None:
    """Tavily search and extract, or None when TAVILY_API_KEY is not set."""
    key = os.environ.get("TAVILY_API_KEY")
    return TavilyTools(_http_post(key)) if key else None


def claude_llm(model: str, max_tokens: int = 2000, client: Any = None) -> LLM:
    """A Claude call as (system, user) -> text. After each call `.usage` is (input tokens, output tokens), which research_agent.metered
    counts against the budget."""
    if client is None:
        import anthropic

        client = anthropic.Anthropic()

    def call(system: str, user: str) -> str:
        msg = client.messages.create(model=model, max_tokens=max_tokens, system=system, messages=[{"role": "user", "content": user}])
        call.usage = (getattr(msg.usage, "input_tokens", 0), getattr(msg.usage, "output_tokens", 0))   # type: ignore[attr-defined]
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")

    return call


def model_name(value: str | None) -> str:
    """A model id for the API. A provider prefix written the LangChain way ('anthropic:claude-sonnet-5-5') is dropped."""
    value = (value or "").strip()
    return (value.split(":", 1)[1] if value.lower().startswith("anthropic:") else value) or MODEL


def research_models(client: Any = None) -> tuple[LLM | None, LLM | None]:
    """(agent, judge) from RESEARCH_MODEL and JUDGE_MODEL; (None, None) without an ANTHROPIC_API_KEY."""
    if client is None and not os.environ.get("ANTHROPIC_API_KEY"):
        return None, None
    return (claude_llm(model_name(os.environ.get("RESEARCH_MODEL")), 4000, client),
            claude_llm(model_name(os.environ.get("JUDGE_MODEL")), 300, client))
