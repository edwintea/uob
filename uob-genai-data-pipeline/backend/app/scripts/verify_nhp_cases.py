import json
import time
import urllib.request

BASE_URL = "http://127.0.0.1:8000"

CASES = [
    ("Case 1 - Contactor NL", {"query": "Find me an NHP contactor rated at 450V with IP56 protection and DIN rail mounting", "top_k": 30, "top_n": 30, "sort_by": "match", "bypass_cache": True}),
    ("Case 2 - Breaker 3P 32A 10kA", {"query": "Show me all 32A three-phase circuit breakers with a 10kA breaking capacity.", "top_k": 30, "top_n": 30, "sort_by": "match", "bypass_cache": True}),
    ("Case 3 - Exact SKU SLA", {"query": "ISOSO532PG", "top_k": 50, "top_n": 50, "sort_by": "match", "bypass_cache": True}),
    ("Case 4 - Compare Models", {"query": "What is the difference between these two product models? (ISOSO532PG vs ISOC532PG)", "top_k": 20, "top_n": 20, "sort_by": "match", "bypass_cache": True}),
    ("Case 5 - Equivalent Alt", {"query": "Find an alternative product with equivalent technical specifications", "top_k": 20, "top_n": 20, "sort_by": "match", "bypass_cache": True}),
    ("Case 6 - SKU + Spec Alt", {"query": "Find an alternative to ISOSO532PG with IP65 and DIN rail mounting", "top_k": 20, "top_n": 20, "sort_by": "match", "bypass_cache": True}),
    ("Case 7 - Relay 24VDC DIN", {"query": "Find a 24V DC relay suitable for DIN rail mounting.", "top_k": 20, "top_n": 20, "sort_by": "match", "bypass_cache": True}),
    ("Case 8 - Price Asc", {"query": "32A circuit breaker", "top_k": 20, "top_n": 20, "sort_by": "price_asc", "bypass_cache": True}),
]

for name, payload in CASES:
    req = urllib.request.Request(
        f"{BASE_URL}/api/products/search",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    wall_ms = round((time.perf_counter() - t0) * 1000, 1)
    timing = data.get("timing_ms") or {}
    top_sku = (data.get("results") or [{}])[0].get("sku")
    print(
        f"{name:28s} | wall={wall_ms:7.1f}ms | vec={timing.get('vector')} | "
        f"exact={data.get('exact_match_found')} | fallback={data.get('fallback_broad_search')} | "
        f"cmp={len(data.get('comparison') or [])} | top={top_sku}"
    )
