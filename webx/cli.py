"""Command-line interface for Web-X Search (docs/SDD.md).

Usage:
    python -m webx "query" [--x] [--monitor] [--interval-hours 24] [--time-range day|week|month|year] [--max 10]
    python -m webx monitor list
    python -m webx monitor run                     # execute all due checks now
    python -m webx monitor pause <id> | resume <id>
    python -m webx history [--limit 20]            # recent stored searches
    python -m webx history "<query fragment>"      # show stored results for a past query

Web results are always returned. X content is only queried with --x (explicit request).
Monitoring is a separate flag — recorded as an active check; execution happens via
`python -m webx monitor run`, scheduled externally (cron / Windows Task Scheduler).
"""
from __future__ import annotations

import argparse
import sys

from .monitor import run_due
from .service import SearchService
from .storage import Storage


def _print_results(title: str, results: list[dict], x_badge: bool = False) -> None:
    print(f"\n=== {title} ({len(results)} results) ===")
    if not results:
        print("  (none)")
        return
    for r in results:
        flags = []
        if r.get("single_source"):
            flags.append("SINGLE-SOURCE")
        corr = r.get("corroborations", 1)
        engines = "+".join(r.get("engines", [r.get("engine", "?")]))
        tier = r.get("tier", "?")
        dscore = r.get("diversity_score")
        score_str = f" diversity={dscore:.2f} ({tier})" if dscore is not None else ""
        print(f"- {r.get('title', '(untitled)')}  [{corr}x corroborated via {engines}]{score_str}")
        if r.get("url"):
            print(f"  {r['url']}")
        if x_badge:
            print("  [indexed sample, not live — X results are a search-engine index, not real-time data]")
        if r.get("snippet"):
            snippet = r["snippet"]
            print(f"  {snippet[:300]}{'…' if len(snippet) > 300 else ''}")
        if flags:
            print(f"  ({', '.join(flags)})")
        print()


def _monitor_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Phase 3 monitoring — recurring checks with update notes.")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list", help="List all monitoring records")
    sub.add_parser("run", help="Execute every due check now and print update notes")
    p = sub.add_parser("pause", help="Pause a monitoring record")
    p.add_argument("id", type=int)
    p = sub.add_parser("resume", help="Resume a paused monitoring record")
    p.add_argument("id", type=int)
    args = parser.parse_args(argv)

    storage = Storage()

    if args.action == "list":
        rows = storage.list_monitoring()
        if not rows:
            print("No monitoring records yet — add one with `python -m webx \"query\" --monitor`.")
            return 0
        for r in rows:
            last = r["last_run_at"] or "never"
            print(f"#{r['id']} [{r['status']}] every {r['interval_hours']:g}h — {r['query']!r}")
            print(f"   last run: {last} · next due: {r['next_run_at'] or '—'}")
        return 0

    if args.action == "pause":
        ok = storage.set_monitoring_status(args.id, "paused")
        print(f"Monitoring #{args.id} paused." if ok else f"No monitoring record #{args.id}.")
        return 0 if ok else 1

    if args.action == "resume":
        ok = storage.set_monitoring_status(args.id, "active", due_now=True)
        print(f"Monitoring #{args.id} resumed (due immediately)." if ok else f"No monitoring record #{args.id}.")
        return 0 if ok else 1

    if args.action == "run":
        service = SearchService()
        outcomes = run_due(service, storage)
        if not outcomes:
            print("No checks due right now.")
            return 0
        for o in outcomes:
            print(f"\n#{o['monitoring_id']} {o['query']!r}")
            print(f"  {o['note']}")
        return 0

    return 1


def _history_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Retrieve past search results from the local SQLite store.")
    parser.add_argument("query", nargs="?", default=None, help="Substring of a past query to show stored results for (omit to list recent queries)")
    parser.add_argument("--limit", type=int, default=20, help="Max recent queries to list (default 20)")
    args = parser.parse_args(argv)

    storage = Storage()

    if not args.query:
        rows = storage.list_queries(limit=args.limit)
        if not rows:
            print("No stored searches yet — run a query first.")
            return 0
        for r in rows:
            xflag = " +X" if r["include_x"] else ""
            print(f"{r['fetched_at']}  [{r['result_count']} results]{xflag}  {r['query']!r}")
        return 0

    data = storage.get_results_for(args.query)
    if not data:
        print(f"No stored search matching {args.query!r}.", file=sys.stderr)
        return 1
    print(f"Query: {data['query']!r}   fetched_at: {data['fetched_at']}   results: {len(data['results'])}")
    for r in data["results"]:
        corr = r.get("corroborations", 1)
        tier = r.get("tier", "?")
        dscore = r.get("diversity_score")
        score_str = f" diversity={dscore:.2f} ({tier})" if dscore is not None else ""
        print(f"- {r.get('title', '(untitled)')}  [{corr}x corroborated]{score_str}")
        if r.get("url"):
            print(f"  {r['url']}")
        if r.get("snippet"):
            snippet = r["snippet"]
            print(f"  {snippet[:300]}{'…' if len(snippet) > 300 else ''}")
        print()
    return 0


def main() -> int:
    if len(sys.argv) >= 2 and sys.argv[1] == "monitor":
        return _monitor_main(sys.argv[2:])
    if len(sys.argv) >= 2 and sys.argv[1] == "history":
        return _history_main(sys.argv[2:])

    parser = argparse.ArgumentParser(description="Unified web + indexed X search (no official X API).")
    parser.add_argument("query", help="Search query")
    parser.add_argument("--x", action="store_true", help="Also search indexed X content (only when explicitly requested)")
    parser.add_argument("--monitor", action="store_true", help="Record this query as a monitoring check (runs via `python -m webx monitor run`)")
    parser.add_argument("--interval-hours", type=float, default=24.0, help="Monitoring interval in hours (default 24; with --monitor)")
    parser.add_argument("--time-range", choices=["day", "week", "month", "year"], default=None, help="Restrict to recent results")
    parser.add_argument("--max", type=int, default=10, help="Max results per provider (default 10)")
    parser.add_argument("--no-cache", action="store_true", help="Bypass the local cache and refetch")
    args = parser.parse_args()

    try:
        service = SearchService()
        data = service.search(
            args.query,
            include_x=args.x,
            time_range=args.time_range,
            max_results=args.max,
            monitor=args.monitor,
            use_cache=not args.no_cache,
            interval_hours=args.interval_hours,
        )
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    cached = " (cached)" if data.get("cached") else ""
    print(f"Query: {data['query']!r}   fetched_at: {data['fetched_at']}{cached}")

    _print_results("WEB RESULTS", data.get("web", []))
    if args.x:
        _print_results("X SIGNALS (indexed sample)", data.get("x") or [], x_badge=True)

    for w in data.get("warnings", []):
        print(f"Warning: {w}", file=sys.stderr)
    if data.get("diversity_note"):
        print(f"Diversity note: {data['diversity_note']}", file=sys.stderr)

    stats = data.get("stats", {})
    avg = stats.get('avg_diversity_score')
    print(f"\nStats: web={stats.get('web_results', 0)} x={stats.get('x_results', 0)} "
          f"domains={stats.get('distinct_domains', 0)} single-source={stats.get('single_source_count', 0)}"
          + (f" avg-diversity={avg:.2f}" if avg is not None else ""))

    if not data.get("web") and not (args.x and data.get("x")):
        print("No results from any provider — check API keys/quota in .env.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
