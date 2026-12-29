"""The research backends with injected transports: Tavily search and extract, and the Claude calls. No network."""

import pytest

from watchline.pr.research_agent import Hit, Refused, metered
from watchline.pr.research_budget import Budget
from watchline.pr.research_tools import TavilyTools, claude_llm, research_models, tavily_tools

URL = "https://www.nycourts.gov/case/1"


class FakePost:
    def __init__(self, data):
        self.data, self.calls = data, []

    def __call__(self, path, body):
        self.calls.append((path, body))
        return self.data


def test_search_sends_domains_only_when_given_and_maps_results():
    post = FakePost({"results": [{"title": "Order", "url": URL, "content": "receiver"}, {"title": "no url"}]})
    tools = TavilyTools(post)
    assert tools.search("pat rivera receiver") == [Hit("Order", URL, "receiver")]
    assert "include_domains" not in post.calls[0][1] and post.calls[0][0] == "/search" and post.calls[0][1]["max_results"] == 6
    tools.search("x", ("nycourts.gov",))
    assert post.calls[1][1]["include_domains"] == ["nycourts.gov"]


def test_fetch_returns_page_text_and_a_failed_page_is_refused_with_its_reason():
    post = FakePost({"results": [{"url": URL, "raw_content": "The Court appoints Pat Rivera"}], "failed_results": []})
    assert TavilyTools(post).fetch(URL) == "The Court appoints Pat Rivera" and post.calls[0] == ("/extract", {"urls": [URL], "extract_depth": "basic"})
    with pytest.raises(Refused, match="timed out"):
        TavilyTools(FakePost({"results": [], "failed_results": [{"url": URL, "error": "timed out"}]})).fetch(URL)
    with pytest.raises(Refused, match="could not be read"):
        TavilyTools(FakePost({"results": [{"url": URL, "raw_content": "  "}]})).fetch(URL)


def test_no_key_means_no_tools(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    assert tavily_tools() is None
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    assert isinstance(tavily_tools(), TavilyTools)


class Msg:
    def __init__(self, text, i=120, o=30):
        self.content = [type("B", (), {"type": "text", "text": text})(), type("B", (), {"type": "tool", "text": "ignored"})()]
        self.usage = type("U", (), {"input_tokens": i, "output_tokens": o})()


class Client:
    def __init__(self):
        self.calls = []
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        return Msg('{"action": "answer", "claims": []}')


def test_claude_llm_joins_text_reports_usage_and_the_budget_counts_it():
    client, budget = Client(), Budget()
    llm = claude_llm("model-x", 500, client)
    run = metered(llm, budget)
    assert run("sys", "user") == '{"action": "answer", "claims": []}'
    assert client.calls[0]["model"] == "model-x" and client.calls[0]["max_tokens"] == 500 and llm.usage == (120, 30) and budget.tokens == 150


def test_models_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("RESEARCH_MODEL", "agent-model")
    monkeypatch.setenv("JUDGE_MODEL", "judge-model")
    client = Client()
    agent, judge = research_models(client)
    agent("s", "u"); judge("s", "u")
    assert [c["model"] for c in client.calls] == ["agent-model", "judge-model"]
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert research_models() == (None, None)


def test_a_langchain_style_model_name_loses_its_provider_prefix(monkeypatch):
    from watchline.pr.research_tools import model_name
    assert model_name("anthropic:claude-sonnet-5-5") == "claude-sonnet-5-5" and model_name("claude-sonnet-5-5") == "claude-sonnet-5-5"
    monkeypatch.setenv("RESEARCH_MODEL", "anthropic:agent-model")
    monkeypatch.setenv("JUDGE_MODEL", "")
    client = Client()
    agent, judge = research_models(client)
    agent("s", "u"); judge("s", "u")
    assert [c["model"] for c in client.calls][0] == "agent-model" and client.calls[1]["model"]   # an empty value falls back to the default


def test_a_rejected_url_is_a_refused_page_but_other_http_errors_still_fail():
    from watchline.pr.research_tools import HttpError

    def failing(status):
        def post(path, body):
            raise HttpError(status)
        return post

    with pytest.raises(Refused, match="HTTP 400"):
        TavilyTools(failing(400)).fetch(URL)
    with pytest.raises(HttpError):
        TavilyTools(failing(401)).fetch(URL)
    with pytest.raises(HttpError):
        TavilyTools(failing(429)).fetch(URL)
