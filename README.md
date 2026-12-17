# Web-X Search

A joint web searching and X (Twitter) machine — one unified search capability over the web and indexed X content, built without any official X API.

## Setup

1. Copy [.env.example](.env.example) to `.env` and fill in your keys:
   ```
   TAVILY_API_KEY=...
   EXA_API_KEY=...
   ```
2. Install dependencies:
   ```
   pip install -r requirements.txt
   ```

## Usage

Full operating instructions (setup, searches, monitoring, scheduling, troubleshooting) live in [OPERATIONS.md](OPERATIONS.md) — start there if you're launching or running the tool for the first time.


```
python -m webx "query"                      # web results (always), Tavily + Exa merged with provenance
python -m webx "query" --x                  # also search indexed X content (only when explicitly requested)
python -m webx "query" --time-range week    # restrict to recent results
python -m webx "query" --monitor [--interval-hours 24]   # record an active monitoring check
python -m webx monitor list                     # show all checks and their next due time
python -m webx monitor run                      # execute every due check now (schedule this with cron/Task Scheduler)
python -m webx monitor pause <id> | resume <id> # control a check
python -m webx "query" --no-cache           # bypass the local cache and refetch
```

Results are cached locally in `data/webx.db` (gitignored, SQLite — no external services) with provenance metadata. Web results and indexed X signals stay in separate sections; single-source results are flagged; engagement metrics are never used as evidence.

## Development

```
pip install -r requirements-dev.txt
python -m pytest tests/ -q
```

Each result carries a weighted source-diversity score (tiered weights with diminishing returns on corroboration count — see docs/SDD.md §9 Q4) alongside the raw corroboration count; both are shown in CLI output and persisted in `data/webx.db`. If no provider is configured or all providers fail, the service degrades honestly (warnings + empty results) instead of crashing — in an interactive agent session you can inject the built-in web-search tool as a fallback callable via `SearchService(fallback=...)`.

## Design

See [docs/SDD.md](docs/SDD.md) for the full design (unified web + indexed-X search, bias contract, roadmap) and [skills/web-x-search/SKILL.md](skills/web-x-search/SKILL.md) for the operational guide.

## Notes / limits

- Indexed X results are a sample of what search engines have indexed — not live, not complete.
- No direct scraping of x.com and no Nitter/XCancel — both off-limits (ToS / dead services).
