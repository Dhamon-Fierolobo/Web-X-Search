"""Phase 3 — scheduled monitoring mode (docs/SDD.md §8).

Recurring checks for time-sensitive queries (e.g. price tracking). Each run produces
an update note rather than a one-off answer, diffed against the previous run so the
note says what changed: new URLs appeared, old ones disappeared, counts moved.

Execution is driven by an external scheduler (cron / Windows Task Scheduler invoking
`python -m webx monitor run`) — this module does not spawn daemons or threads.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from .storage import Storage

MAX_SNAPSHOT_URLS = 20


def _urls(results: list[dict]) -> list[str]:
    seen: dict[str, None] = {}
    for r in results or []:
        u = (r.get("url") or "").strip()
        if u and u not in seen:
            seen[u] = None
    return list(seen)[:MAX_SNAPSHOT_URLS]


def build_note(ran_at: str, web_results: int, distinct_domains: int, avg_diversity: Optional[float],
               new_urls: list[str], removed_urls: list[str]) -> str:
    """Human-readable update note for one run. Honest about what changed and what didn't."""
    parts = [f"{ran_at} · {web_results} web results, {distinct_domains} domains"]
    if avg_diversity is not None:
        parts[0] += f", avg diversity {avg_diversity:.2f}"
    changes = []
    if new_urls:
        changes.append(f"+{len(new_urls)} new ({new_urls[0]})")
    if removed_urls:
        changes.append(f"-{len(removed_urls)} gone ({removed_urls[0]})")
    if not changes:
        changes.append("no URL changes since last run")
    return " · ".join(parts + ["; ".join(changes)])


def run_check(service: Any, storage: Storage, record: dict, now: Optional[datetime] = None) -> dict:
    """Execute one monitoring check and persist the update note. Never raises on a
    failed search — an empty/failed result is still recorded honestly as a run."""
    ran_at = (now or datetime.now(timezone.utc)).isoformat()
    try:
        out = service.search(record["query"], include_x=False, use_cache=False)
        web = out.get("web") or []
        stats = out.get("stats") or {}
        warnings = list(out.get("warnings") or [])
    except Exception as e:  # provider/service failure must not kill the whole batch
        web, stats, warnings = [], {}, [f"search failed: {e}"]

    current_urls = _urls(web)
    prev_urls = storage.latest_run_urls(record["id"])
    new_urls = [u for u in current_urls if u not in prev_urls]
    removed_urls = [u for u in prev_urls if u not in current_urls]

    note = build_note(ran_at, len(web), stats.get("distinct_domains", 0),
                      stats.get("avg_diversity_score"), new_urls, removed_urls)
    if warnings:
        note += " · warnings: " + "; ".join(warnings[:2])

    run = storage.record_run(
        record["id"], ran_at, record["query"], len(web),
        stats.get("distinct_domains", 0), stats.get("avg_diversity_score"), note,
        new_urls, removed_urls, current_urls,
    )
    return {"monitoring_id": record["id"], "query": record["query"], "ran_at": ran_at,
            "note": note, "web_results": len(web), "new_urls": new_urls,
            "removed_urls": removed_urls, "next_run_at": run["next_run_at"],
            "warnings": warnings}


def run_due(service: Any, storage: Storage, now: Optional[datetime] = None) -> list[dict]:
    """Run every active monitoring record that is due. Returns per-check outcomes."""
    results = []
    for record in storage.get_due(now=now):
        try:
            results.append(run_check(service, storage, record, now=now))
        except Exception as e:  # one bad check must not block the rest
            results.append({"monitoring_id": record["id"], "query": record["query"],
                            "ran_at": (now or datetime.now(timezone.utc)).isoformat(),
                            "note": f"run failed: {e}", "web_results": 0,
                            "new_urls": [], "removed_urls": [], "next_run_at": None,
                            "warnings": [str(e)]})
    return results
