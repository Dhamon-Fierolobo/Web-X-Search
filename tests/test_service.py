"""SearchService tests — dedupe/corroboration, diversity score, fallback, cache.
No network: providers are fakes with canned results."""
import pytest

from webx.service import SearchService, classify_result, diversity_score
from webx.storage import Storage


class FakeProvider:
    def __init__(self, name="fake", results=None, error=None):
        self.name = name
        self.results = results or []
        self.error = error
        self.calls = 0

    def search(self, query=None, max_results=10, time_range=None, include_domains=None):
        self.calls += 1
        if self.error:
            raise RuntimeError(self.error)
        return {"engine": self.name, "results": [dict(r) for r in self.results]}


def _web_result(url="https://example.com/a", title="A", score=0.9):
    return {"title": title, "url": url, "snippet": "snip", "score": score}


def _service(tmp_path, providers, fallback=None):
    storage = Storage(db_path=tmp_path / "t.db")
    return SearchService(providers=providers, storage=storage, fallback=fallback)


# -- diversity score math (SDD §9 Q4) -----------------------------------------
def test_classify_result():
    assert classify_result({"source_type": "x", "url": "https://x.com/u/status/1"}) == "x_post"
    assert classify_result({"source_type": "web", "url": "https://news.google.com/rss?x=1"}) == "aggregator"
    assert classify_result({"source_type": "web", "url": "https://www.reddit.com/r/a"}) == "aggregator"
    assert classify_result({"source_type": "web", "url": "https://example.com/article"}) == "secondary"


def test_diversity_score_diminishing_returns():
    # secondary tier (2.0), single source: 2 * (1 / 1.5) = 1.333
    assert diversity_score({"source_type": "web", "url": "https://example.com/a", "corroborations": 1}) == pytest.approx(1.333, abs=0.001)
    # secondary tier, 4 corroborations: 2 * (4 / 4.5) = 1.778 — saturates below the weight
    assert diversity_score({"source_type": "web", "url": "https://example.com/a", "corroborations": 4}) == pytest.approx(1.778, abs=0.001)
    # X post tier (1.0) regardless of engagement — no engagement field is read at all
    assert diversity_score({"source_type": "x", "url": "https://x.com/u/status/1", "corroborations": 1}) == pytest.approx(0.667, abs=0.001)
    # aggregator tier (0.5)
    assert diversity_score({"source_type": "web", "url": "https://news.google.com/x", "corroborations": 1}) == pytest.approx(0.333, abs=0.001)


# -- dedupe / corroboration ---------------------------------------------------
def test_same_url_across_engines_is_corroborated(tmp_path):
    p1 = FakeProvider("tavily", [_web_result()])
    p2 = FakeProvider("exa", [_web_result()])
    svc = _service(tmp_path, [p1, p2])
    out = svc.search("q", use_cache=False)
    assert len(out["web"]) == 1
    r = out["web"][0]
    assert r["corroborations"] == 2
    assert set(r["engines"]) == {"tavily", "exa"}
    assert r["single_source"] is False
    assert r["tier"] == "secondary"
    assert r["diversity_score"] > 0


def test_single_source_flagged(tmp_path):
    p1 = FakeProvider("tavily", [_web_result()])
    svc = _service(tmp_path, [p1])
    out = svc.search("q", use_cache=False)
    assert out["web"][0]["single_source"] is True
    assert out["stats"]["single_source_count"] == 1


# -- graceful degradation (SDD §9 Q1) ------------------------------------------
def test_failing_provider_still_answers(tmp_path):
    bad = FakeProvider("bad", error="boom")
    good = FakeProvider("good", [_web_result()])
    svc = _service(tmp_path, [bad, good])
    out = svc.search("q", use_cache=False)
    assert len(out["web"]) == 1
    assert any("bad failed" in w for w in out["warnings"])


def test_fallback_used_when_no_provider_answers(tmp_path):
    def fallback(query=None, include_x=False, max_results=10, time_range=None):
        return {"web": [{"title": "FB", "url": "https://fallback.example/a", "snippet": "s"}]}

    svc = _service(tmp_path, [], fallback=fallback)
    out = svc.search("q", use_cache=False)
    assert len(out["web"]) == 1
    assert out["web"][0]["url"] == "https://fallback.example/a"
    assert any("built-in fallback" in w for w in out["warnings"])


def test_no_providers_no_fallback_is_honest_not_crash(tmp_path):
    svc = _service(tmp_path, [])
    out = svc.search("q", use_cache=False)
    assert out["web"] == []
    assert any("built-in web-search tool" in w for w in out["warnings"])


def test_x_only_when_requested(tmp_path):
    p = FakeProvider("fake", [{"title": "post", "url": "https://x.com/u/status/1", "snippet": "s"}])
    svc = _service(tmp_path, [p])
    out = svc.search("q", include_x=False, use_cache=False)
    assert out["x"] is None
    # X provider path must not be called at all when not requested
    assert p.calls == 1  # web only


# -- cache ----------------------------------------------------------------------
def test_second_call_uses_cache(tmp_path):
    p = FakeProvider("fake", [_web_result()])
    svc = _service(tmp_path, [p])
    out1 = svc.search("q", use_cache=True)
    calls_after_first = p.calls
    out2 = svc.search("q", use_cache=True)
    assert out2["cached"] is True
    assert p.calls == calls_after_first
    assert len(out2["web"]) == 1
