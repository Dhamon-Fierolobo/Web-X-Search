"""Storage layer tests — SQLite roundtrip, TTL cache, monitoring seam (no network)."""
import json
from datetime import datetime, timezone

from webx.storage import Storage, hash_query


def _result(url="https://example.com/a", title="A", source_type="web"):
    return {
        "title": title,
        "url": url,
        "snippet": "snip",
        "score": 0.9,
        "source_type": source_type,
        "engine": "fake",
        "corroborations": 2,
        "engines": ["tavily", "exa"],
        "single_source": False,
        "tier": "secondary",
        "diversity_score": 1.6,
    }


def test_save_and_get_cached_roundtrip(tmp_path):
    s = Storage(db_path=tmp_path / "t.db")
    rec = s.save("hello world", "multi", False, [_result()])
    assert rec["query_hash"] == hash_query("hello world", "multi", False)

    cached = s.get_cached(rec["query_hash"], ttl_hours=6.0)
    assert cached is not None
    assert cached["query"] == "hello world"
    assert len(cached["results"]) == 1
    r = cached["results"][0]
    assert r["url"] == "https://example.com/a"
    # provenance meta survives the roundtrip
    assert r["corroborations"] == 2
    assert r["engines"] == ["tavily", "exa"]
    assert r["tier"] == "secondary"
    assert r["diversity_score"] == 1.6
    assert r["single_source"] is False


def test_cache_expires_with_negative_ttl(tmp_path):
    s = Storage(db_path=tmp_path / "t.db")
    rec = s.save("q", "multi", False, [_result()])
    assert s.get_cached(rec["query_hash"], ttl_hours=-1.0) is None


def test_cache_miss_for_unknown_hash(tmp_path):
    s = Storage(db_path=tmp_path / "t.db")
    assert s.get_cached("doesnotexist", ttl_hours=6.0) is None


def test_save_replaces_results_for_same_query(tmp_path):
    s = Storage(db_path=tmp_path / "t.db")
    rec = s.save("q", "multi", False, [_result()])
    s.save("q", "multi", False, [_result(url="https://example.com/b", title="B")])
    cached = s.get_cached(rec["query_hash"], ttl_hours=6.0)
    assert len(cached["results"]) == 1
    assert cached["results"][0]["url"] == "https://example.com/b"


def test_list_queries_and_get_results_for(tmp_path):
    s = Storage(db_path=tmp_path / "t.db")
    s.save("price of widget", "multi", False, [_result()])
    s.save("other query", "multi", False, [_result(url="https://example.com/b", title="B")])
    rows = s.list_queries()
    assert len(rows) == 2
    assert rows[0]["query"] == "other query"  # newest first
    assert rows[1]["result_count"] == 1
    data = s.get_results_for("widget")
    assert data is not None and data["query"] == "price of widget"
    assert len(data["results"]) == 1
    assert data["results"][0]["url"] == "https://example.com/a"
    assert data["results"][0]["diversity_score"] == 1.6
    assert s.get_results_for("nonexistent-fragment") is None


def test_monitoring_add_and_list(tmp_path):
    s = Storage(db_path=tmp_path / "t.db")
    rec1 = s.add_monitoring("price of widget", "multi", note="first")
    rec2 = s.add_monitoring("other query", "multi", note="second")
    assert rec1["status"] == "active"
    assert rec1["id"] is not None and rec1["query"] == "price of widget"
    rows = s.list_monitoring()
    assert len(rows) == 2
    # newest first
    assert rows[0]["query"] == "other query"
    assert rows[1]["query"] == "price of widget"
    assert all(r["status"] == "active" for r in rows)
    assert all(r["interval_hours"] == 24.0 for r in rows)
