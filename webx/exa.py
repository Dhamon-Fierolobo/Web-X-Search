"""Exa provider — free-tier web search backend for Web-X Search.

Wraps the official exa-py SDK behind a small interface so it can be swapped
for Tavily or the built-in agent tool later (see docs/SDD.md §9 Q1).
Credentials come from EXA_API_KEY in .env — never hardcoded, never printed.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from dotenv import load_dotenv
from exa_py import Exa

DEFAULT_NUM_RESULTS = 10
SNIPPET_LIMIT = 500


def _get(obj: Any, key: str, default: Any = None) -> Any:
    """Read a field from either a mapping or an SDK object."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


class ExaProvider:
    def __init__(self, api_key: Optional[str] = None):
        load_dotenv()
        self.api_key = api_key or os.getenv("EXA_API_KEY")
        if not self.api_key:
            raise RuntimeError(
                "No EXA_API_KEY found. Add it to your .env file (see .env.example)."
            )
        self.client = Exa(api_key=self.api_key)

    def search(
        self,
        query: str,
        max_results: int = DEFAULT_NUM_RESULTS,
        time_range: Optional[str] = None,
        include_domains: Optional[list] = None,
        include_text: bool = False,
        **kwargs: Any,
    ) -> dict:
        """Run an Exa search and return normalized results with provenance.

        Returns {"query": ..., "engine": "exa", "fetched_at": ..., "results": [...]}
        where each result has title/url/snippet plus the engine and fetch time.
        """
        # Map the shared time_range onto Exa's published-date window.
        days = {"day": 1, "week": 7, "month": 30, "year": 365}.get(time_range or "")
        if days is not None:
            kwargs["start_published_date"] = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
        response = self.client.search(
            query=query,
            num_results=max_results,
            include_domains=include_domains,
            contents={"text": True} if include_text else None,
            **kwargs,
        )
        fetched_at = datetime.now(timezone.utc).isoformat()
        results = []
        for item in _get(response, "results", []) or []:
            text = _get(item, "text") if include_text else None
            snippet = (text[:SNIPPET_LIMIT] + "…") if isinstance(text, str) and len(text) > SNIPPET_LIMIT else (text or "")
            results.append({
                "title": _get(item, "title", "") or "",
                "url": _get(item, "url", "") or "",
                "snippet": snippet,
                "published_date": _get(item, "published_date"),
                "score": _get(item, "score"),
                "engine": "exa",
                "fetched_at": fetched_at,
            })
        return {
            "query": query,
            "engine": "exa",
            "fetched_at": fetched_at,
            "results": results,
        }
