"""Tavily provider — free-tier web search backend for Web-X Search.

Wraps the official tavily-python SDK behind a small interface so it can be
swapped for Exa or the built-in agent tool later (see docs/SDD.md §9 Q1).
Credentials come from TAVILY_API_KEY in .env — never hardcoded, never printed.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Optional

from dotenv import load_dotenv
from tavily import TavilyClient

DEFAULT_MAX_RESULTS = 10


class TavilyProvider:
    def __init__(self, api_key: Optional[str] = None):
        load_dotenv()
        self.api_key = api_key or os.getenv("TAVILY_API_KEY")
        if not self.api_key:
            raise RuntimeError(
                "No TAVILY_API_KEY found. Add it to your .env file (see .env.example)."
            )
        self.client = TavilyClient(api_key=self.api_key)

    def search(
        self,
        query: str,
        max_results: int = DEFAULT_MAX_RESULTS,
        search_depth: str = "basic",
        time_range: Optional[str] = None,
        include_domains: Optional[list] = None,
        include_answer: bool = False,
        **kwargs: Any,
    ) -> dict:
        """Run a Tavily search and return normalized results with provenance.

        Returns {"query": ..., "engine": "tavily", "fetched_at": ..., "results": [...]}
        where each result has title/url/snippet plus the engine and fetch time.
        """
        response = self.client.search(
            query=query,
            max_results=max_results,
            search_depth=search_depth,
            time_range=time_range,
            include_domains=include_domains,
            include_answer=include_answer,
            **kwargs,
        )
        fetched_at = datetime.now(timezone.utc).isoformat()
        results = []
        for item in response.get("results", []):
            results.append({
                "title": item.get("title", ""),
                "url": item.get("url", ""),
                "snippet": item.get("content", ""),
                "score": item.get("score"),
                "engine": "tavily",
                "fetched_at": fetched_at,
            })
        return {
            "query": query,
            "engine": "tavily",
            "fetched_at": fetched_at,
            "answer": response.get("answer") if include_answer else None,
            "results": results,
        }
