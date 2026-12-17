# SDD — Web-X Search

**Status:** Draft v0.2 · 2026-12-13 · Working directory: `Web-X Search`
**Author:** ivanu + agent
**Scope note (v0.2):** No official X API is involved in this solution — the X layer works through indexed search only.

## 1. Problem statement

We want a single, strengthened search capability that combines **web searching** with **indexed X (Twitter) content** — one interface, not two tools glued together. The X layer is built on legitimate, non-API routes: indexed search via web engines, never direct scraping and never unofficial front-ends.

## 2. Goals

1. **Unified search** — one query returns web results (always) plus indexed X posts (only when explicitly requested by the user/prompt) in a single ranked/grouped view.
2. **Bias-free, reliable information gathering** — results are drawn from multiple independent sources; no single engine's ranking dominates; provenance is always shown; viral engagement is never treated as truth.
3. **Honest degradation** — when the X layer can't be reached or returns nothing, the web layer still works and says so.
4. **Opt-in X search** — indexed X content is only queried when the user asks for it; it is never silently added to a general query.
5. **Optional scheduled monitoring** — recurring checks (e.g. price tracking) are a separate flag, not part of every search.

## 3. Non-goals / constraints

- No scraping of x.com directly (violates X Terms of Service; risks account bans).
- No Nitter/XCancel or similar unofficial front-ends (dead, under legal pressure — see §7).
- No claim that indexed results are complete or live; they are a sample of what search engines have indexed.
- Not an archive: no full-history X access.
- No official X API involvement in this solution.

## 4. Architecture

```
            ┌───────────────┐
 query ───► │ SearchService │ (unified entry point)
            └──────┬────────┘
        ┌──────────┴──────────┐
        ▼                     ▼
  WebSearchProvider     XIndexer
  (web_search tool,     (site:x.com inurl:status
   Google/Bing)          queries via the same provider)
        │                     │
        └──────────┬──────────┘
                   ▼
            ResultNormalizer
       (dedupe, classify source type, attach provenance)
                   ▼
            Synthesizer / Renderer
       (group by source, flag single-source claims,
        show recency + engagement separately from truth)
```

### Components

| Component | Responsibility | Status |
|---|---|---|
| `SearchService` | Unified entry: takes a query, fans out to providers, merges results | Built — `webx/service.py` (Tavily + Exa fan-out, dedupe by URL, cross-engine corroboration) |
| `WebSearchProvider` | Runs web search queries; returns normalized result list | Built — `webx/tavily.py` + `webx/exa.py` behind a common interface (agent's built-in tool remains the zero-config fallback) |
| `XIndexer` | Builds indexed-X queries via domain filtering (`include_domains=["x.com"]`) through the same providers; parses post links and dates. **Runs only when the user explicitly requests X content** | Built — implemented in `webx/service.py` as a provider query with domain restriction (the API-equivalent of `site:x.com` operators, since our backends are Tavily/Exa rather than Google/Bing) |
| `ResultNormalizer` | Dedupes by URL / post ID; classifies source type (web article vs X post vs profile page); attaches provenance (engine, date seen, index lag caveat) | Built — dedupe + corroboration in `webx/service.py`; storage layer persists provenance (`webx/storage.py`) |
| `Synthesizer` | Groups results, flags single-source claims, separates engagement metrics from factual content, always shows citations | Built — separate web/X sections + single-source flagging in `webx/cli.py`; no engagement metrics are used anywhere |

## 5. The "bias-free" contract

This is the part that makes it more than a search wrapper:

1. **Multiple independent sources** — never rely on one engine's ranking; where possible, query two engines or at least apply time filters and `inurl:status` to surface individual posts rather than profile/partner pages.
2. **Provenance always visible** — every result carries its source (engine + URL), date seen, and the caveat that X results are indexed samples, not live data.
3. **Engagement ≠ truth** — like counts / reposts are shown as engagement signals, never as evidence of accuracy or importance.
4. **Single-source flagging** — a claim supported by exactly one source is labeled as such; corroboration across independent sources raises confidence.
5. **Recency labeling** — results carry their date and an explicit "indexed/sample, not live" marker for X content.
6. **No amplification of viral posts** — ranking prefers diversity (distinct authors/domains) over raw engagement.
7. **Honest failure** — if the X layer returns nothing or errors, say so; never fill gaps with invented results.

## 6. Data flow

1. User submits a query (+ optional account filter, time window). The prompt may also request X content — that is the only trigger for `XIndexer`.
2. `SearchService` fans out web search always; it adds one or more X-index queries in parallel **only when explicitly requested**.
3. Results are normalized and deduped; X posts get an "indexed sample" badge.
4. Synthesizer groups by source type, flags single-source claims, renders with citations.
5. If the X layer returns nothing or errors, the web results still render and the gap is stated explicitly.
6. **Monitoring mode** (separate flag): when set, `SearchService` also schedules recurring checks for the query — e.g. price tracking for a product — with each run producing an update note rather than a one-off answer. Monitoring is never on by default and is only enabled when the nature of the search calls for it (ongoing/time-sensitive topics), not for one-shot lookups.

## 7. Current state & known blockers (2026-12-13)

| Item | State | Notes |
|---|---|---|
| Web search layer | Agent's built-in web-search tool (zero-config) + free provider APIs | See §9 Q1 for the recommended providers and why. Needs time filters to surface individual posts, not profiles. |
| Free provider APIs | Tavily **wired and verified live** (`webx/tavily.py` + `scripts/smoke_tavily.py`); Exa **wired and verified live** (`webx/exa.py` + `scripts/smoke_exa.py`, one real search passed 2026-12-13) | Google Custom Search is closed to new customers (ends Jan 2027); Bing Web Search APIs were retired Aug 2025 — neither is viable for a new project. Serper offers a one-time 2,500-query grant (Google results) for prototyping only. |
| Indexed X search | Works via `site:x.com inurl:status` queries | Free, no account needed; indexed only (not live); rate limits on rapid queries ("unusual traffic" checks) — pace yourself. DuckDuckGo is strong for per-account lookups. |
| Nitter / XCancel | Not viable | Cease-and-desist letters Aug/Sep 2026; nitter.net shows legal notice only; xcancel returns HTTP 451 (suspended). Do not build on these. |
| Direct scraping of x.com | Not allowed | Violates ToS; risks bans. |
| Logged-in browser browsing | Works manually | Full search UI, hashtags, replies/media tabs — but this is human browsing, not automation. |

## 8. Roadmap

- **Phase 1 (done 2026-12-13):** Unified query interface over web + indexed X via Tavily/Exa providers; bias contract enforced in synthesis; opt-in X flag and monitoring flag designed into `SearchService` from day one. Local SQLite caching included.
- **Phase 2:** Persistent storage/caching of results with provenance metadata — local SQLite file in the workspace (`data/webx.db`, gitignored) via stdlib `sqlite3`; no external services. Free provider APIs (Tavily primary, Exa secondary) are already wired and verified live as of 2026-12-13. Also implemented 2026-12-13: weighted source-diversity score per result (§9 Q4) persisted in SQLite meta, and graceful degradation — missing keys or failing providers no longer crash the service; an optional injected fallback callable (built-in agent web-search tool in interactive sessions) is used when nothing else answers.
- **Phase 3 (done 2026-12-13):** Scheduled monitoring mode — recurring checks for time-sensitive queries (e.g. price tracking), each run producing an update note diffed against the previous run (new/removed URLs, counts, avg diversity) rather than a one-off answer. `--monitor` records an active check; execution happens via `python -m webx monitor run`, scheduled externally with cron / Windows Task Scheduler — no daemon is spawned by this project. Records can be paused/resumed (`monitor pause|resume <id>`); runs are persisted in the `monitoring_runs` table.

## 9. Open questions — resolved (2026-12-13)

### Q1 — Best free web search providers
**Decision: Tavily as primary, Exa as secondary; agent's built-in web-search tool as zero-config fallback for interactive use.**
- **Tavily** — 1,000 credits/month, no card required (basic search = 1 credit), ~100 RPM on dev keys, returns snippets plus optional page text. Best default: high quota, low friction, built for agent grounding.
- **Exa** — $10 of credit monthly (~2,500 Lite searches), no card required, neural/semantic search with page text in every result. Independent index from Tavily — this is what keeps the bias contract honest: two providers do not share a ranking model or an index.
- **Not viable for a new project:** Google Custom Search (closed to new customers; ends Jan 1, 2027) and Bing Web Search APIs (retired August 2025). Serper's one-time 2,500-query grant is fine for prototyping but not a sustainable default.
- **Not recommended:** self-hosted SearXNG — unlimited in theory but requires hosting plus upstream engine ToS compliance; heavy lifting for a personal project.
- The agent's built-in web-search tool remains the zero-config path when no API key is configured (interactive sessions), with Tavily/Exa as the production backend behind the same interface.

**Impact on a fully free solution — and how fast it falls back:** both tiers are genuinely card-free but not unlimited. Combined they sustain roughly 1,000–2,500 searches per month depending on usage mix (Tavily ~1,000 basic credits; Exa ~2,500 Lite or ~1,400 Auto) — comfortable for a personal project at low/moderate volume, hard-capped beyond that. They also introduce third-party dependency: queries leave the machine and are processed by external services under their ToS. The built-in web-search tool has no quota of its own but exists only inside this agent environment — it cannot be called from an arbitrary standalone app. Fallback behavior is immediate, not threshold-based: as soon as Tavily/Exa return an error (quota exhausted, rate limit, outage) or no key is configured, `SearchService` degrades to the built-in tool rather than failing hard — first failure triggers it, not a usage percentage. In Phase 1 this fallback *is* the default path by construction (no keys are configured yet); Tavily/Exa only become primary once keys exist and credits remain.

### Q2 — X search trigger
**Decision: opt-in only.** `XIndexer` runs exclusively when the user/prompt explicitly requests X content (e.g. "what are people saying on X about…"). General queries never silently include indexed X results. This keeps general web answers clean and avoids implying live coverage we don't have.

### Q3 — Scheduled monitoring
**Decision: separate flag, not part of every search.** Monitoring (recurring checks producing update notes — e.g. price tracking for a product) is enabled only when the nature of the search calls for it: ongoing/time-sensitive topics. One-shot lookups never trigger it. It ships in Phase 3 behind its own flag, designed into `SearchService` from day one so the interface doesn't change later.

### Q4 — Confidence model (in depth)
**Decision: weighted source-diversity score as the primary signal, with simple corroboration count kept as a visible secondary metric.**

The two candidates and why they differ:

*Simple corroboration count* — "N independent sources say X." Cheap to compute (count distinct domains/authors supporting a claim), easy to explain, but it is blind to *who* those sources are. Three near-identical press releases from the same network score as three corroborations; one primary source plus two reposts of that same post also scores high. It rewards volume over independence — exactly the failure mode the bias contract exists to prevent.

*Weighted source-diversity score* — each supporting source contributes a weight based on its independence and reliability, then contributions are combined (e.g. summed with diminishing returns) so that correlated sources add less than genuinely independent ones. A claim supported by one primary/official source plus two unrelated secondary sources scores higher than the same count from three near-identical outlets. It also naturally handles X content: a viral post and its 50 reposts are *one* signal, not fifty — engagement is explicitly excluded from the score (see §5).

Why this wins for us: it directly encodes "bias-free" as an operational property rather than a vibe. It degrades gracefully — with only one source available, the score stays low and the claim is labeled single-source; with many correlated sources, the score saturates instead of inflating. The cost is complexity: weights need to be defined (e.g. primary/official > independent secondary > aggregator/repost) and documented so results are auditable.

Practical shape for Phase 1 (implemented 2026-12-13): tiered weight per result — primary = 3 (reserved; not auto-classified), independent secondary = 2, aggregator/repost = 0.5 (small documented host list), X post = 1 regardless of engagement — combined with diminishing returns on corroboration count: `score = weight * (c / (c + 0.5))` where c is the number of engine sightings for that URL. The raw corroboration count is shown alongside it so users can see both; per-result tier and score are persisted in SQLite meta. Weights remain tunable starting defaults, not empirically validated.
