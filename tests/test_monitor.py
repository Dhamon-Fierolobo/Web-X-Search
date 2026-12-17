"""Phase 3 monitoring tests — due detection, run recording, update-note diffing.
No network: stub services / fake providers with canned results."""
from datetime import datetime, timedelta, timezone

import pytest

from webx.monitor import build_note, run_check, run_due
from webx.service import SearchService
from webx.storage import Storage


class StubService:
    """Minimal stand-in for SearchService — returns canned web results."""

    def __init__(self, web):
        self.web = web
        self.calls = 0

    def search(self, query=None, include_x=False, use_cache=True, **kwargs):
        self.calls += 1
        domains = len({u.split("/")[2] for u in (r.get("url") or "" for r in self.web) if u})
        return {"query": query, "web": [dict(r) for r in self.web],
                "stats": {"distinct_domains": domains, "avg_diversity_score": 1.5},
                "warnings": []}


def _web(url):
    return {"title": url, "url": url, "snippet": "s", "score": 0.9}


# -- due detection -------------------------------------------------------------
def test_new_record_is_due_immediately(tmp_path):
    s = Storage(db_path=tmp_path / "t.db")
    rec = s.add_monitoring("price of widget", "multi", interval_hours=24.0)
    due = s.get_due()
    assert [r["id"] for r in due] == [rec["id"]]


def test_paused_record_is_not_due(tmp_path):
    s = Storage(db_path=tmp_path / "t.db")
    rec = s.add_monitoring("q", "multi")
    s.set_monitoring_status(rec["id"], "paused")
    assert s.get_due() == []


def test_future_record_is_not_due(tmp_path):
    s = Storage(db_path=tmp_path / "t.db")
    rec = s.add_monitoring("q", "multi", interval_hours=24.0)
    # simulate a run that just happened: next_run_at is 24h in the future
    with s._conn() as conn:
        conn.execute("UPDATE monitoring SET last_run_at=?, next_run_at=? WHERE id=?",
                     (datetime.now(timezone.utc).isoformat(),
                      (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat(), rec["id"]))
    assert s.get_due() == []


# -- run recording & diffing ---------------------------------------------------
def test_run_check_records_note_and_advances_next_run(tmp_path):
    s = Storage(db_path=tmp_path / "t.db")
    rec = s.add_monitoring("price of widget", "multi", interval_hours=24.0)
    svc = StubService([_web("https://shop-a.com/item"), _web("https://shop-b.com/item")])
    out = run_check(svc, s, rec)
    assert out["web_results"] == 2
    assert set(out["new_urls"]) == {"https://shop-a.com/item", "https://shop-b.com/item"}
    assert out["removed_urls"] == []  # first run — nothing to remove
    runs = s.list_runs(rec["id"])
    assert len(runs) == 1
    assert "2 web results" in runs[0]["note"]
    updated = s.get_monitoring(rec["id"])
    assert updated["last_run_at"] is not None
    next_due = datetime.fromisoformat(updated["next_run_at"])
    last = datetime.fromisoformat(updated["last_run_at"])
    assert (next_due - last) == timedelta(hours=24)


def test_second_run_diffs_against_previous(tmp_path):
    s = Storage(db_path=tmp_path / "t.db")
    rec = s.add_monitoring("q", "multi", interval_hours=24.0)
    svc = StubService([_web("https://a.com/1"), _web("https://b.com/2")])
    run_check(svc, s, rec)
    # results change between runs
    svc.web = [_web("https://a.com/1"), _web("https://c.com/3")]
    out = run_check(svc, s, rec)
    assert out["new_urls"] == ["https://c.com/3"]
    assert out["removed_urls"] == ["https://b.com/2"]
    runs = s.list_runs(rec["id"])
    assert len(runs) == 2
    assert "+1 new" in runs[0]["note"] and "-1 gone" in runs[0]["note"]


def test_run_due_executes_only_due_records(tmp_path):
    s = Storage(db_path=tmp_path / "t.db")
    due = s.add_monitoring("due query", "multi")
    future = s.add_monitoring("future query", "multi")
    with s._conn() as conn:
        conn.execute("UPDATE monitoring SET next_run_at=? WHERE id=?",
                     ((datetime.now(timezone.utc) + timedelta(hours=48)).isoformat(), future["id"]))
    svc = StubService([_web("https://a.com/1")])
    outcomes = run_due(svc, s)
    assert [o["monitoring_id"] for o in outcomes] == [due["id"]]


def test_run_check_survives_service_failure(tmp_path):
    class FailingService:
        def search(self, *a, **kw):
            raise RuntimeError("boom")

    s = Storage(db_path=tmp_path / "t.db")
    rec = s.add_monitoring("q", "multi")
    out = run_check(FailingService(), s, rec)
    assert out["web_results"] == 0
    assert any("boom" in w for w in out["warnings"])
    # the failure is still recorded as a run — honestly, not silently skipped
    assert len(s.list_runs(rec["id"])) == 1


# -- integration with real SearchService + fake provider -------------------------
class _FakeProvider:
    def __init__(self, results):
        self.results = results

    def search(self, query=None, max_results=10, time_range=None, include_domains=None):
        return {"engine": "fake", "results": [dict(r) for r in self.results]}


def test_run_due_with_real_service(tmp_path):
    storage = Storage(db_path=tmp_path / "t.db")
    provider = _FakeProvider([{"title": "A", "url": "https://shop-a.com/item", "snippet": "s", "score": 0.9}])
    service = SearchService(providers=[provider], storage=storage)
    rec = storage.add_monitoring("price of widget", "multi", interval_hours=12.0)
    outcomes = run_due(service, storage)
    assert len(outcomes) == 1
    assert outcomes[0]["web_results"] == 1
    runs = storage.list_runs(rec["id"])
    assert len(runs) == 1
    assert "shop-a.com" in runs[0]["note"] or "https://shop-a.com/item" in runs[0]["note"]
