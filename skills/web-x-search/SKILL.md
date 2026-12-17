---
name: web-x-search
display-name: Web + X Search
description: Bias-free unified search across the web and indexed X (Twitter) posts. Use when asked to research a topic, find what people are saying on X, or gather information from multiple sources with provenance.
user-invocable: true
---

# Web + X Search

Unified search over the web and indexed X content. Design rationale lives in [docs/SDD.md](../../docs/SDD.md) — read it before changing behavior. This file is the operational guide.

## When to use
- Research questions where both articles and public posts matter (news, trends, brand mentions, "what are people saying about X").
- Any request for information that should not rest on a single source or a single engine's ranking.

## How to run a query
1. Run the web search first — it is the backbone of every answer.
2. **Only if the user explicitly requests X content** (e.g. "what are people saying on X about…"), add indexed-X queries in parallel:
   - General topic: `site:x.com inurl:status "<query>"` (add a time filter, e.g. past week)
   - Per account: `site:x.com/<username> <topic>` (DuckDuckGo is strong for this)
   General queries never silently include X results — if the user didn't ask, don't query it.
3. Pace yourself — rapid repeated queries trigger "unusual traffic" checks on Google.
4. Never fetch x.com directly or use Nitter/XCancel — both are off-limits (ToS / dead services).
5. **Monitoring mode is a separate flag**, never the default: only enable recurring checks when the nature of the search calls for it (e.g. price tracking for a product). One-shot lookups stay one-shot. When enabled, `--monitor` records an active check; execution happens via `python -m webx monitor run` — schedule that command externally (cron / Windows Task Scheduler) for recurring checks. Each run produces an update note diffed against the previous run (new/removed URLs, counts, avg diversity).

## How to present results
- Show provenance for every result: source engine + URL, date seen, and an "indexed sample, not live" badge on X posts.
- Keep web sources and indexed X signals in separate sections; do not merge them into one ranked list as if they were equivalent evidence.
- Label single-source claims as such; corroboration across independent sources raises confidence.
- Show engagement (likes/reposts) only as an engagement signal — never as proof of accuracy or importance.
- If the X layer returns nothing, say so explicitly. Never fill gaps with invented results.

## Limits to state honestly
- Indexed X results are a sample of what search engines have indexed — not live, not complete, no full archive.
- No official X API is involved in this solution — do not present any `xsearch` client as a working path.
- Logged-in browser browsing of x.com works manually for humans, but automation must go through indexed search.
