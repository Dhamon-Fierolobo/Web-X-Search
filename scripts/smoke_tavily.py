"""Smoke test: one real Tavily search through the provider layer.

Run from the repo root:  python scripts/smoke_tavily.py
Prints a few results and exits non-zero on failure. Never prints the API key.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from webx.tavily import TavilyProvider

QUERY = "Tavily Search API"

try:
    provider = TavilyProvider()
    data = provider.search(QUERY, max_results=5)
except Exception as e:
    print(f"SMOKE TEST FAILED: {e}", file=sys.stderr)
    sys.exit(1)

print(f"Engine: {data['engine']}  |  fetched_at: {data['fetched_at']}  |  results: {len(data['results'])}")
for r in data["results"]:
    print(f"- [{r['score'] if r['score'] is not None else '?'}] {r['title']}\n  {r['url']}")
print("SMOKE TEST PASSED")
