"""Unified SearchService — the single entry point for Web-X Search (docs/SDD.md).

Behavior contract (see SDD §5 bias contract):
- Web results are always returned; X content only when explicitly requested.
- Results from independent providers are merged with provenance, never silently
  ranked as equivalent evidence — web and X stay in separate sections.
- Cross-engine corroboration is counted per result (same URL seen by both engines).
- Single-source claims/results are flagged; engagement metrics are never used.
- If a provider fails, the other still answers and the gap is stated honestly.
- Weighted source-diversity score (SDD §9 Q4): each result carries a tiered weight
  (primary=3, independent secondary=2, aggregator/repost=0.5, X post=1 regardless of
  engagement) combined with diminishing returns on corroboration count. The raw
  corroboration count is kept alongside it so both are visible.
- Graceful degradation: missing keys or failing providers never crash the service;
  an optional injected fallback callable (e.g. the agent's built-in web-search tool)
  is used when no provider can answer, and the gap is stated honestly otherwise.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlsplit

from .exa import ExaProvider
from .storage import Storage, hash_query
from .tavily import TavilyProvider

DEFAULT_TTL_HOURS = 6.0
X_DOMAIN = "x.com"

# --- Weighted source-diversity score (SDD §9 Q4) ---------------------------
TIER_WEIGHTS = {"primary": 3.0, "secondary": 2.0, "aggregator": 0.5, "x_post": 1.0}
# Small documented set of known aggregator/repost hosts — everything else web is
# treated as an independent secondary source. Primary/official sources are NOT
# auto-classified (no reliable registry); the tier exists for explicit overrides.
AGGREGATOR_HOSTS = {
    "news.google.com", "feedly.com", "flipboard.com", "reddit.com",
    "quora.com", "search.yahoo.com", "bing.com", "duckduckgo.com",
}


def classify_result(r: dict) -> str:
    """Classify a normalized result into a diversity tier (SDD §9 Q4)."""
    if r.get("source_type") == "x":
        return "x_post"
    host = urlsplit(r.get("url") or "").netloc.lower()
    host = host[4:] if host.startswith("www.") else host
    if host in AGGREGATOR_HOSTS or any(host.endswith("." + a) for a in AGGREGATOR_HOSTS):
        return "aggregator"
    return "secondary"


def diversity_score(r: dict) -> float:
    """Weighted source-diversity score for one result.

    weight * (c / (c + 0.5)) where c = corroboration count — diminishing returns:
    a single-source result scores ~2/3 of its tier, and the score saturates at the
    tier weight instead of inflating with more sightings. Engagement is never used.
    """
    tier = classify_result(r)
    w = TIER_WEIGHTS[tier]
    c = max(1, int(r.get("corroborations", 1) or 1))
    return round(w * (c / (c + 0.5)), 3)


def _host_of(url: str) -> str:
    host = urlsplit(url or "").netloc.lower()
    return host[4:] if host.startswith("www.") else host


class SearchService:
    def __init__(self, providers: Optional[list] = None, storage: Optional[Storage] = None,
                 fallback: Optional[Any] = None):
        """providers: explicit list (tests/embedding). Otherwise built from .env;
        missing keys are tolerated — the provider is skipped with a warning instead
        of raising at startup. `fallback` is an optional callable invoked when no
        provider can answer (e.g. the agent's built-in web-search tool in interactive
        sessions); it must accept (query, include_x=..., max_results=..., time_range=...)
        and return a normalized result list or None."""
        self._init_warnings: list[str] = []
        if providers is not None:
            self.providers = providers
        else:
            built = []
            for cls in (TavilyProvider, ExaProvider):
                try:
                    built.append(cls())
                except Exception as e:
                    self._init_warnings.append(f"{cls.__name__} unavailable: {e}")
            self.providers = built
        self.storage = storage or Storage()
        self.fallback = fallback

    # -- internal -----------------------------------------------------------
    def _run_provider(self, provider: Any, query: str, include_x: bool, max_results: int, time_range: Optional[str]) -> tuple[list[dict], Optional[str]]:
        """Run one provider; return (normalized results, error message or None)."""
        try:
            # Indexed X via domain filtering — no scraping, no official API.
            data = provider.search(
                query=query,
                max_results=max_results,
                time_range=time_range,
                include_domains=[X_DOMAIN] if include_x else None,
            )
        except Exception as e:
            label = getattr(provider, "name", None) or provider.__class__.__name__
            return [], f"{label} failed: {e}"
        results = []
        for r in data.get("results", []):
            r["source_type"] = "x" if include_x else "web"
            r["engine"] = data.get("engine", provider.__class__.__name__)
            results.append(r)
        return results, None

    def _dedupe_and_corroborate(self, web: list[dict], x: list[dict]) -> tuple[list[dict], list[dict]]:
        """Merge same-URL results across engines; count corroboration per URL."""
        def merge(items: list[dict]) -> list[dict]:
            by_url: dict[str, dict] = {}
            for r in items:
                url = (r.get("url") or "").strip()
                if not url:
                    continue
                parts = urlsplit(url)
                key = f"{parts.scheme}://{parts.netloc}{parts.path}".rstrip("/").lower()
                existing = by_url.get(key)
                if existing is None:
                    r["corroborations"] = 1
                    r["engines"] = [r.get("engine", "?")]
                    by_url[key] = r
                else:
                    existing["corroborations"] += 1
                    eng = r.get("engine", "?")
                    if eng not in existing["engines"]:
                        existing["engines"].append(eng)
                    # keep the higher-scored version's content
                    if (r.get("score") or 0) > (existing.get("score") or 0):
                        existing["snippet"] = r.get("snippet", existing.get("snippet", ""))
                        existing["score"] = r.get("score")
            return list(by_url.values())
        return merge(web), merge(x)

    def _run_fallback(self, query: str, include_x: bool, max_results: int, time_range: Optional[str]) -> tuple[list[dict], list[dict], Optional[str]]:
        """Invoke the injected fallback (e.g. built-in agent web-search tool).
        Returns (web, x, error_or_None). Never raises."""
        if self.fallback is None:
            return [], [], "no fallback available"
        try:
            data = self.fallback(query=query, include_x=include_x, max_results=max_results, time_range=time_range)
        except Exception as e:
            return [], [], f"fallback failed: {e}"
        if not data:
            return [], [], "fallback returned nothing"
        web = [dict(r, source_type="web") for r in (data.get("web") or [])]
        x = [dict(r, source_type="x") for r in (data.get("x") or [])] if include_x else []
        return web, x, None

    # -- public API -----------------------------------------------------------
    def search(self, query: str, include_x: bool = False, time_range: Optional[str] = None,
               max_results: int = 10, monitor: bool = False, use_cache: bool = True,
               ttl_hours: float = DEFAULT_TTL_HOURS, interval_hours: float = 24.0) -> dict:
        """Unified search. X content only when include_x=True (explicit user request)."""
        qhash = hash_query(query, "multi", include_x)
        if use_cache:
            cached = self.storage.get_cached(qhash, ttl_hours=ttl_hours)
            if cached is not None:
                web = [r for r in cached["results"] if r.get("source_type") != "x"]
                x = [r for r in cached["results"] if r.get("source_type") == "x"]
                return {
                    "query": cached["query"],
                    "fetched_at": cached["fetched_at"],
                    "cached": True,
                    "web": web,
                    "x": x if include_x else None,
                    "include_x": cached.get("include_x", False),
                    "warnings": [],
                    "diversity_note": None,
                    "stats": {
                        "web_results": len(web),
                        "x_results": len(x) if include_x else 0,
                        "distinct_domains": len({_host_of(r.get("url", "")) for r in web if r.get("url")}),
                        "single_source_count": sum(1 for r in web + x if r.get("single_source")),
                        "avg_diversity_score": _avg_diversity(web + x),
                    },
                }

        warnings: list[str] = list(self._init_warnings)
        web_results: list[dict] = []
        x_results: list[dict] = []

        for provider in self.providers:
            results, err = self._run_provider(provider, query, include_x=False, max_results=max_results, time_range=time_range)
            if err:
                warnings.append(err)
            web_results.extend(results)

        if include_x:
            for provider in self.providers:
                results, err = self._run_provider(provider, query, include_x=True, max_results=max_results, time_range=time_range)
                if err:
                    warnings.append(err)
                x_results.extend(results)

        # Graceful degradation (SDD §9 Q1): no provider answered → try the injected
        # fallback (built-in agent tool in interactive sessions) before giving up.
        if not web_results and self.fallback is not None:
            fb_web, fb_x, fb_err = self._run_fallback(query, include_x, max_results, time_range)
            if fb_web or fb_x:
                web_results = fb_web
                x_results = fb_x
                warnings.append("All configured providers failed/unavailable — used the built-in fallback instead.")
            elif fb_err and "no fallback available" not in fb_err:
                warnings.append(f"Fallback unusable ({fb_err}); no results from any provider.")
        elif not web_results and self.fallback is None:
            if not self.providers:
                warnings.append("No search providers configured — in an interactive agent session, use the built-in web-search tool instead.")
            else:
                warnings.append("All providers failed; no fallback available.")

        web_merged, x_merged = self._dedupe_and_corroborate(web_results, x_results)

        # Bias contract: flag single-source results and low diversity honestly.
        for r in web_merged + x_merged:
            if r.get("corroborations", 1) == 1:
                r["single_source"] = True
            else:
                r["single_source"] = False
            r["tier"] = classify_result(r)
            r["diversity_score"] = diversity_score(r)
        web_domains = {_host_of(r.get("url", "")) for r in web_merged if r.get("url")}
        x_authors = {r.get("url", "").rstrip("/").split("/")[-1] for r in x_merged if r.get("url")}
        diversity_note = None
        if web_results and len(web_domains) <= 1:
            diversity_note = "All web results come from a single domain — treat as low-diversity evidence."
        if include_x and not x_merged:
            warnings.append("X layer returned nothing (indexed sample may be empty or the query is too narrow).")

        output = {
            "query": query,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "cached": False,
            "web": web_merged,
            "x": x_merged if include_x else None,
            "include_x": include_x,
            "warnings": warnings,
            "diversity_note": diversity_note,
            "stats": {
                "web_results": len(web_merged),
                "x_results": len(x_merged) if include_x else 0,
                "distinct_domains": len(web_domains),
                "single_source_count": sum(1 for r in web_merged + x_merged if r.get("single_source")),
                "avg_diversity_score": _avg_diversity(web_merged + x_merged),
            },
        }

        # Persist (web + X rows with provenance; never secrets).
        self.storage.save(query, "multi", include_x, web_merged + x_merged)

        if monitor:
            rec = self.storage.add_monitoring(query, "multi", note="requested via CLI flag",
                                              interval_hours=interval_hours)
            output["warnings"].append(
                f"Monitoring recorded (id {rec['id']}, every {interval_hours:g}h) — runs via `python -m webx monitor run`; schedule that command with cron/Task Scheduler for recurring checks."
            )

        return output


def _avg_diversity(results: list[dict]) -> Optional[float]:
    scores = [r.get("diversity_score") for r in results if r.get("diversity_score") is not None]
    if not scores:
        return None
    return round(sum(scores) / len(scores), 3)
