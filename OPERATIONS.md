# Web-X Search — Operating Guide

Detailed instructions for launching and operating the tool. Everything below assumes you're in `C:\Users\ivanu\Projects\Web-X Search` with Python 3 installed and dependencies installed (see step 0).

## 0. One-time setup

```powershell
cd "C:\Users\ivanu\Projects\Web-X Search"
pip install -r requirements.txt        # runtime deps
# or, for development/tests:
pip install -r requirements-dev.txt
```

Create `.env` from the example and fill in your keys (never commit it):

```powershell
copy .env.example .env
```

Then edit `.env`:
```
TAVILY_API_KEY=tvly-...
EXA_API_KEY=<your-exa-key>
```
Without keys the tool still runs but degrades honestly (empty results + warnings) — in an interactive agent session you can inject the built-in web-search tool as a fallback instead.

## 1. Launching / operating searches

All commands run from the project root: `python -m webx ...`

| Command | What it does |
|---|---|
| `python -m webx "query"` | Web results (always), Tavily + Exa merged with provenance |
| `python -m webx "query" --x` | Also search indexed X content — **only when you explicitly ask**; never added silently |
| `python -m webx "query" --time-range week` | Restrict to recent results (day/week/month/year) |
| `python -m webx "query" --max 5` | Max results per provider (default 10) |
| `python -m webx "query" --no-cache` | Bypass the local SQLite cache and refetch |
| `python -m webx "query" --monitor --interval-hours 24` | Record an active monitoring check for this query |

Output layout: WEB RESULTS section (separate from X), each result shows corroboration count + engines, a weighted diversity score with tier (e.g. `diversity=1.33 (secondary)`), and SINGLE-SOURCE flags; stats line at the bottom (web/x counts, distinct domains, single-source count, avg diversity). X results carry an "indexed sample, not live" badge — they are a search-engine index, never real-time data.

Results are cached in `data/webx.db` (gitignored SQLite) for 6 hours; use `--no-cache` to force fresh fetches.

## 2. Monitoring mode (Phase 3)

Monitoring is **opt-in per query** and only for time-sensitive topics (price tracking, availability, etc.) — never the default.

```powershell
# Add a check (due immediately on first run):
python -m webx "Kizer Knives V4488bc2" --monitor --interval-hours 24

# See all checks and their next due time:
python -m webx monitor list

# Execute every due check now — prints an update note per check, diffed against the previous run:
python -m webx monitor run

# Control a check:
python -m webx monitor pause 4     # stop it from running
python -m webx monitor resume 4    # reactivate; due immediately
```

Each `monitor run` produces an update note like:
```
#4 'Kizer Knives V4488bc2'
  2026-12-13T18:03:49Z · 20 web results, 14 domains, avg diversity 1.33 · +20 new (https://kizerknives.com/products/v4488c1)
```
The note says what changed since the previous run (new URLs appeared / old ones gone / counts moved) and records warnings if a provider failed — failures are recorded as runs, not silently skipped.

**Scheduling recurring checks:** this project does not spawn daemons or install tasks itself. To make checks actually recur, schedule `monitor run` externally. On Windows (Task Scheduler), e.g. daily at 09:00:

```powershell
schtasks /Create /TN "Web-X Search Monitor" /TR "python -m webx monitor run" /SC DAILY /ST 09:00 /RU %USERNAME%
```
(run from the project directory, or use the full path to `python` and set the working directory in Task Scheduler's "Start in" field). On Linux/macOS cron:
```
0 9 * * * cd "/path/to/Web-X Search" && python -m webx monitor run >> data/monitor.log 2>&1
```

## 2b. Accessing past results / the database

All searches are stored locally in `data/webx.db` (gitignored SQLite — no external services). Two ways to access it:

**Via the CLI (read-only, recommended):**
```powershell
python -m webx history                      # recent stored searches (newest first) with result counts
python -m webx history --limit 50           # show more
python -m webx history "Kizer"              # full stored results for the latest matching query
```
`history <fragment>` matches case-insensitively against past query text and prints title/URL/snippet plus corroboration count, tier and diversity score — exactly what was shown at search time.

**Raw access (any SQLite tool):** the file is a plain SQLite database — open it with DB Browser for SQLite or any client, or query from Python:
```powershell
python -c "import sqlite3; c=sqlite3.connect('data/webx.db'); print([r for r in c.execute('select query_hash, substr(query,1,60), fetched_at from queries order by id desc limit 10')])"
```
Schema: `queries` (one row per search — hash/query/engine/include_x/timestamps), `results` (normalized results with provenance in a JSON `meta` column: corroborations, engines, single_source, tier, diversity_score), `monitoring` + `monitoring_runs` (Phase 3 checks and their update notes). Never edit the file by hand while the tool is running — it's rewritten on every search.

## 3. Tests & development

```powershell
python -m pytest tests/ -q     # 22 tests, no network needed (fake providers)
```

## 4. Troubleshooting

- **"No results from any provider"** → check `.env` keys are present and valid; Tavily ~1,000 credits/month, Exa ~2,500 Lite searches/month — quota exhaustion shows as warnings, not crashes
- **X section empty with `--x`** → the indexed sample may genuinely be empty for narrow queries; it's stated honestly in a warning, never filled with invented results
- **Stale results** → cache TTL is 6h; use `--no-cache` or wait out the window
- **Monitoring not running on schedule** → verify the external scheduler actually fired (check Task Scheduler history / cron logs); `monitor run` only executes what's due

## 5. Hard limits to keep in mind

- Indexed X results are a sample of what search engines have indexed — never live, never complete
- No direct scraping of x.com and no Nitter/XCancel (ToS / dead services) — by design
- Monitoring notes describe URL changes, not price deltas or semantic "what changed" analysis — that's the honest current scope
