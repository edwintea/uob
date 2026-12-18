import copy
import math
import re
import threading
import time
from typing import Any, Dict, List, Literal, Optional, Tuple

from app.repositories.product_repo import ProductVectorRepository

SearchSortBy = Literal["match", "price_asc", "price_desc", "sku"]

_SEARCH_CACHE_TTL_S = 60.0
_SEARCH_CACHE_MAX_ENTRIES = 256
_SEARCH_CACHE_LOCK = threading.Lock()
_SEARCH_CACHE: Dict[Tuple[str, int, str, str], Tuple[float, Dict[str, Any]]] = {}

_SKU_LIKE_RE = re.compile(r"^[A-Z0-9]+(?:[._-][A-Z0-9]+)+$")

_INTENT_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "contactor": ("contactor", "mc", "ca7", "100-c", "100s"),
    "breaker": ("breaker", "mccb", "mcb", "rcbo", "rcd"),
    "relay": ("relay", "contactor relay", "700-"),
    "switch": ("switch", "transfer switch", "isolator", "disconnect"),
}

_COMPARE_PHRASES: Tuple[str, ...] = (
    "what is the difference between these two product models",
    "what is the difference between",
    "difference between these two",
    "difference between",
    "compare two product models",
    "compare these two",
    "compare models",
    " vs ",
    " versus ",
    "diff ",
)


def invalidate_search_cache() -> None:
    """Call after re-ingestion so cached results never serve stale catalog data."""
    with _SEARCH_CACHE_LOCK:
        _SEARCH_CACHE.clear()


def _get_cached_search(
    cache_key: Tuple[str, int, str, str],
) -> Optional[Dict[str, Any]]:
    now = time.monotonic()
    with _SEARCH_CACHE_LOCK:
        entry = _SEARCH_CACHE.get(cache_key)
        if not entry:
            return None
        expires_at, payload = entry
        if now >= expires_at:
            _SEARCH_CACHE.pop(cache_key, None)
            return None
        return copy.deepcopy(payload)


def _set_cached_search(
    cache_key: Tuple[str, int, str, str],
    payload: Dict[str, Any],
) -> None:
    now = time.monotonic()
    with _SEARCH_CACHE_LOCK:
        if len(_SEARCH_CACHE) >= _SEARCH_CACHE_MAX_ENTRIES:
            expired_keys = [k for k, (exp, _) in _SEARCH_CACHE.items() if now >= exp]
            for k in expired_keys:
                _SEARCH_CACHE.pop(k, None)
            if len(_SEARCH_CACHE) >= _SEARCH_CACHE_MAX_ENTRIES:
                oldest_key = next(iter(_SEARCH_CACHE))
                _SEARCH_CACHE.pop(oldest_key, None)
        _SEARCH_CACHE[cache_key] = (now + _SEARCH_CACHE_TTL_S, copy.deepcopy(payload))


def _normalize_mounting(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    cleaned = str(value).strip().lower().replace("-", " ").replace("_", " ")
    if "din" in cleaned and "rail" in cleaned:
        return "DIN_RAIL"
    if "panel" in cleaned:
        return "PANEL_MOUNT"
    if "surface" in cleaned:
        return "SURFACE_MOUNT"
    return cleaned.upper().replace(" ", "_")


def _normalize_voltage(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    return "".join(str(value).split()).upper()


def _extract_voltage_from_meta(meta: Dict[str, Any]) -> Optional[str]:
    for key in ("voltage_raw", "voltage_norm", "voltage"):
        val = meta.get(key)
        if val not in (None, "", "N/A"):
            return str(val)
    return None


def _extract_mounting_from_meta(meta: Dict[str, Any]) -> Optional[str]:
    val = meta.get("mounting")
    if val in (None, "", "N/A"):
        return None
    return _normalize_mounting(str(val))


def _clean_numeric(value: Any) -> Optional[float]:
    if value in (None, "", -1, "-1") or isinstance(value, bool):
        return None
    try:
        num = float(value)
        if math.isnan(num) or math.isinf(num) or num == -1.0:
            return None
        return round(num, 4)
    except (TypeError, ValueError):
        return None


def _clean_price_numeric(value: Any) -> Optional[float]:
    num = _clean_numeric(value)
    if num is None or num < 0.0:
        return None
    return round(num, 2)


def _clean_int(value: Any) -> Optional[int]:
    if value in (None, "", -1, "-1") or isinstance(value, bool):
        return None
    try:
        num = int(float(value))
        return None if num == -1 else num
    except (TypeError, ValueError):
        return None


def _extract_price_from_text(text: str, label_patterns: List[str]) -> Optional[float]:
    if not text:
        return None
    for pat in label_patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            cleaned = m.group(1).replace("$", "").replace(",", "").strip()
            val = _clean_price_numeric(cleaned)
            if val is not None:
                return val
    return None


def _extract_price_tiers_from_meta(
    meta: Dict[str, Any],
    doc_text: str = "",
) -> Optional[Dict[str, Any]]:
    new_price = _clean_price_numeric(meta.get("new_price"))
    if new_price is None:
        new_price = _extract_price_from_text(
            doc_text,
            [
                r"\bnew[_\s-]*price\s*[:=]?\s*\$?\s*([0-9]+(?:\.[0-9]+)?)",
                r"\bNew Price\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)",
            ],
        )

    t3_price = _clean_price_numeric(meta.get("t3_price"))
    if t3_price is None:
        t3_price = _extract_price_from_text(
            doc_text,
            [
                r"\bt3[_\s-]*price\s*[:=]?\s*\$?\s*([0-9]+(?:\.[0-9]+)?)",
                r"\bT3\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)",
            ],
        )

    t2_price = _clean_price_numeric(meta.get("t2_price"))
    if t2_price is None:
        t2_price = _extract_price_from_text(
            doc_text,
            [
                r"\bt2[_\s-]*price\s*[:=]?\s*\$?\s*([0-9]+(?:\.[0-9]+)?)",
                r"\bT2\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)",
            ],
        )

    list_price = _clean_price_numeric(meta.get("list_price"))
    if list_price is None:
        list_price = _extract_price_from_text(
            doc_text,
            [
                r"\blist[_\s-]*price\s*[:=]?\s*\$?\s*([0-9]+(?:\.[0-9]+)?)",
                r"\bList Price\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)",
            ],
        )

    tier_pairs = [
        ("New Price", new_price),
        ("T3", t3_price),
        ("T2", t2_price),
        ("List Price", list_price),
    ]
    valid = [(label, val) for label, val in tier_pairs if val is not None]
    if not valid:
        return None

    lowest_tier, lowest_price = min(valid, key=lambda item: item[1])
    highest_tier, highest_price = max(valid, key=lambda item: item[1])
    tier_spread = round(highest_price - lowest_price, 2)

    return {
        "new_price": new_price,
        "t3_price": t3_price,
        "t2_price": t2_price,
        "list_price": list_price,
        "lowest_price": lowest_price,
        "highest_price": highest_price,
        "lowest_tier": lowest_tier,
        "highest_tier": highest_tier,
        "tier_spread": tier_spread,
    }


def parse_query_specs(query: str) -> Dict[str, Any]:
    """Extracts technical specification hints from the user query for initial filtering."""
    filters: Dict[str, Any] = {}

    ip_match = re.search(r"\b(IP\d{2}[A-Z]?)\b", query, re.IGNORECASE)
    if ip_match:
        filters["ip_rating"] = ip_match.group(1).upper()

    if re.search(r"\bDIN[\s-]?rail\b", query, re.IGNORECASE):
        filters["mounting"] = "DIN_RAIL"
    elif re.search(r"\bpanel[\s-]?mount(?:ing)?\b", query, re.IGNORECASE):
        filters["mounting"] = "PANEL_MOUNT"
    elif re.search(r"\bsurface[\s-]?mount(?:ing)?\b", query, re.IGNORECASE):
        filters["mounting"] = "SURFACE_MOUNT"

    voltage_match = re.search(
        r"\b(\d+(?:\.\d+)?\s*(?:V\s*(?:AC|DC)|VAC|VDC|kV|V))\b",
        query,
        re.IGNORECASE,
    )
    if voltage_match:
        filters["voltage"] = "".join(voltage_match.group(1).split()).upper()

    current_match = re.search(r"\b(\d+(?:\.\d+)?)\s*A\b", query)
    if current_match:
        filters["current_a"] = float(current_match.group(1))

    breaking_match = re.search(r"\b(\d+(?:\.\d+)?)\s*kA\b", query, re.IGNORECASE)
    if breaking_match:
        filters["breaking_ka"] = float(breaking_match.group(1))

    if re.search(r"\b(3[\s-]?phase|three[\s-]?phase|3P|3[\s-]?pole)\b", query, re.IGNORECASE):
        filters["phases"] = 3
    elif re.search(r"\b(1[\s-]?phase|single[\s-]?phase|1P|1[\s-]?pole)\b", query, re.IGNORECASE):
        filters["phases"] = 1

    return filters


def _has_compare_intent(query: str) -> bool:
    """Detects comparison phrases in text search queries."""
    q_padded = f" {' '.join(query.lower().split())} "
    return any(phrase in q_padded for phrase in _COMPARE_PHRASES)


def _normalize_context_skus(context_skus: Optional[List[str]]) -> List[str]:
    if not context_skus:
        return []
    deduped: List[str] = []
    for raw in context_skus:
        cleaned = str(raw or "").strip().upper()
        if cleaned and cleaned not in deduped:
            deduped.append(cleaned)
    return deduped


def _extract_compare_skus(
    query: str,
    context_skus: Optional[List[str]] = None,
) -> Optional[Tuple[str, str]]:
    """Extracts two SKUs for comparison queries, reading context_skus as fallback."""
    if not _has_compare_intent(query):
        return None

    stop_tokens = {
        "WHAT", "IS", "THE", "DIFFERENCE", "BETWEEN", "THESE", "TWO", "PRODUCT",
        "MODELS", "MODEL", "COMPARE", "VERSUS", "VS", "AND", "OR", "WITH",
        "FOR", "FROM", "NHP", "ISO", "AC", "DC", "IP56", "IP65", "IP67",
        "DIN", "RAIL",
    }
    candidates = re.findall(r"\b[A-Z0-9]{5,}\b", query.upper())
    skus: List[str] = []
    for tok in candidates:
        if tok in stop_tokens or tok.isdigit():
            continue
        if re.search(r"\d", tok) and tok not in skus:
            skus.append(tok)

    if len(skus) >= 2:
        return skus[0], skus[1]

    ctx = _normalize_context_skus(context_skus)
    if len(ctx) >= 2:
        return ctx[0], ctx[1]

    return None


def _looks_like_nonexistent_sku(query: str, lexical_hits: List[Dict[str, Any]]) -> bool:
    if lexical_hits:
        return False
    q = query.strip().upper()
    if len(q) < 4 or " " in q:
        return False
    return bool(_SKU_LIKE_RE.fullmatch(q))


def _detect_query_intents(query: str) -> List[str]:
    q = query.lower()
    return [
        intent
        for intent, kws in _INTENT_KEYWORDS.items()
        if any(re.search(rf"\b{re.escape(kw)}\b", q) for kw in kws)
    ]


def _intent_mismatch_penalty(item: Dict[str, Any], intents: List[str]) -> int:
    if not intents:
        return 0
    hay = f"{item.get('product_name', '')} {item.get('sku', '')}".lower()
    matched = any(
        kw in hay
        for intent in intents
        for kw in _INTENT_KEYWORDS.get(intent, ())
    )
    return 0 if matched else 1


def _build_chroma_where(spec_filters: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    clauses: List[Dict[str, Any]] = []
    for key, val in spec_filters.items():
        if key == "voltage":
            clauses.append(
                {
                    "$or": [
                        {"voltage_norm": {"$eq": val}},
                        {"voltage_raw": {"$eq": val}},
                        {"voltage": {"$eq": val}},
                    ]
                }
            )
        else:
            clauses.append({key: {"$eq": val}})

    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


def _extract_specs_from_meta(meta: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "voltage": _extract_voltage_from_meta(meta),
        "current_a": _clean_numeric(meta.get("current_a")),
        "phases": _clean_int(meta.get("phases")),
        "breaking_ka": _clean_numeric(meta.get("breaking_ka")),
        "ip_rating": meta.get("ip_rating") or None,
        "mounting": _extract_mounting_from_meta(meta),
    }


def _count_populated_specs(specs: Dict[str, Any]) -> int:
    return sum(1 for v in specs.values() if v not in (None, "", "N/A"))


def _evaluate_match(
    specs: Dict[str, Any],
    spec_filters: Dict[str, Any],
) -> Tuple[bool, List[str], List[str]]:
    matched_points: List[str] = []
    differences: List[str] = []

    for key, expected in spec_filters.items():
        actual = specs.get(key)

        if key == "voltage":
            expected_cmp = _normalize_voltage(str(expected))
            actual_cmp = _normalize_voltage(str(actual)) if actual is not None else None
            if actual_cmp and actual_cmp == expected_cmp:
                matched_points.append(f"voltage={actual}")
            else:
                differences.append(
                    f"voltage: requested '{expected}', product has '{actual or 'N/A'}'"
                )
        elif key == "mounting":
            expected_cmp = _normalize_mounting(str(expected))
            actual_cmp = _normalize_mounting(str(actual)) if actual is not None else None
            if actual_cmp and actual_cmp == expected_cmp:
                matched_points.append(f"mounting={actual_cmp}")
            else:
                differences.append(
                    f"mounting: requested '{expected}', product has '{actual or 'N/A'}'"
                )
        elif key == "ip_rating":
            expected_cmp = str(expected).upper()
            actual_cmp = str(actual).upper() if actual is not None else None
            if actual_cmp and actual_cmp == expected_cmp:
                matched_points.append(f"ip_rating={actual_cmp}")
            else:
                differences.append(
                    f"ip_rating: requested '{expected}', product has '{actual or 'N/A'}'"
                )
        elif key in ("current_a", "breaking_ka"):
            expected_num = _clean_numeric(expected)
            actual_num = _clean_numeric(actual)
            if actual_num is not None and expected_num is not None and actual_num == expected_num:
                matched_points.append(f"{key}={actual_num}")
            else:
                differences.append(
                    f"{key}: requested '{expected}', product has '{actual if actual is not None else 'N/A'}'"
                )
        elif key == "phases":
            expected_int = _clean_int(expected)
            actual_int = _clean_int(actual)
            if actual_int is not None and expected_int is not None and actual_int == expected_int:
                matched_points.append(f"phases={actual_int}")
            else:
                differences.append(
                    f"phases: requested '{expected}', product has '{actual if actual is not None else 'N/A'}'"
                )
        else:
            if actual == expected:
                matched_points.append(f"{key}={expected}")
            else:
                differences.append(
                    f"{key}: requested '{expected}', product has '{actual or 'N/A'}'"
                )

    is_exact = len(differences) == 0 and len(spec_filters) > 0
    return is_exact, matched_points, differences


def _lexical_hits_from_collection(
    repo: Any,
    query: str,
    limit: int = 20,
    allow_token_scan: bool = False,
) -> List[Dict[str, Any]]:
    """Direct SKU lookup first, then bounded token scan fallback when needed."""
    q_norm = " ".join(query.lower().split())
    q_upper = query.strip().upper()
    if not q_norm:
        return []

    collection = getattr(repo, "collection", None)
    if collection is None or not hasattr(collection, "get"):
        return []

    if q_upper and re.fullmatch(r"[A-Z0-9._-]{3,}", q_upper):
        try:
            exact_got = collection.get(
                where={
                    "$and": [
                        {"sku": {"$eq": q_upper}},
                        {"record_kind": {"$eq": "NHP_PRODUCT"}},
                    ]
                },
                include=["metadatas", "documents"],
            )
            e_ids = (exact_got or {}).get("ids") or []
            e_metas = (exact_got or {}).get("metadatas") or []
            e_docs = (exact_got or {}).get("documents") or []
            if e_metas:
                return [
                    {
                        "chunk_id": e_ids[i] if i < len(e_ids) else q_upper,
                        "metadata": e_metas[i],
                        "document": e_docs[i] if i < len(e_docs) else "",
                        "distance": 0.01,
                        "exact_lexical": True,
                    }
                    for i in range(min(len(e_metas), limit))
                    if isinstance(e_metas[i], dict)
                ]
        except Exception:
            pass

    if not allow_token_scan:
        return []

    tokens = [t for t in re.findall(r"[a-z0-9]+", q_norm) if len(t) >= 2]
    if not tokens:
        return []

    scan_limit = min(max(limit * 8, 120), 400)
    try:
        got = collection.get(
            where={"record_kind": {"$eq": "NHP_PRODUCT"}},
            limit=scan_limit,
            include=["metadatas"],
        )
    except Exception:
        try:
            got = collection.get(limit=scan_limit, include=["metadatas"])
        except Exception:
            return []

    ids = (got or {}).get("ids") or []
    metas = (got or {}).get("metadatas") or []

    scored: List[Tuple[float, Dict[str, Any]]] = []
    for idx, meta in enumerate(metas):
        if not isinstance(meta, dict):
            continue
        sku = str(meta.get("sku") or "").strip()
        name = str(meta.get("product_name") or "").strip()
        hay = f"{sku} {name}".lower()

        score = 0.0
        if sku.lower() == q_norm:
            score += 100.0
        elif q_norm in sku.lower():
            score += 60.0
        if name.lower() == q_norm:
            score += 90.0
        elif q_norm in name.lower():
            score += 50.0

        token_hits = sum(1 for t in tokens if t in hay)
        if token_hits:
            score += (token_hits / len(tokens)) * 25.0

        if score >= 20.0:
            scored.append(
                (
                    score,
                    {
                        "chunk_id": ids[idx] if idx < len(ids) else sku,
                        "metadata": meta,
                        "document": "",
                        "distance": round(max(0.01, 1.0 / score), 4),
                        "exact_lexical": score >= 50.0,
                    },
                )
            )

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in scored[:limit]]


def _extract_sort_price(item: Dict[str, Any]) -> Optional[float]:
    tiers = item.get("price_tiers") or {}
    for key in ("new_price", "lowest_price", "t3_price", "t2_price", "list_price"):
        val = _clean_price_numeric(tiers.get(key))
        if val is not None:
            return val
    return None


def _sort_search_items(
    items: List[Dict[str, Any]],
    sort_by: SearchSortBy,
    query_intents: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    intents = query_intents or []

    def match_key(it: Dict[str, Any]) -> Tuple[int, int, int, int, int, float, str]:
        is_exact_rank = 0 if it.get("is_exact_match") else 1
        lexical_rank = 0 if it.get("_exact_lexical") else 1
        diff_count = len(it.get("differences") or [])
        intent_penalty = _intent_mismatch_penalty(it, intents)
        populated_neg = -int(it.get("detected_specs_count") or 0)
        dist = it.get("distance")
        dist_val = (
            float(dist)
            if isinstance(dist, (int, float)) and not math.isnan(float(dist))
            else 9999.0
        )
        sku_str = str(it.get("sku") or "")
        return (
            is_exact_rank,
            lexical_rank,
            diff_count,
            intent_penalty,
            populated_neg,
            dist_val,
            sku_str,
        )

    if sort_by == "sku":
        return sorted(items, key=lambda it: (str(it.get("sku") or "").lower(), match_key(it)))

    if sort_by == "price_asc":
        def asc_key(it: Dict[str, Any]) -> Tuple[int, float, Tuple[int, int, int, int, int, float, str]]:
            p = _extract_sort_price(it)
            return (0 if p is not None else 1, p if p is not None else float("inf"), match_key(it))
        return sorted(items, key=asc_key)

    if sort_by == "price_desc":
        def desc_key(it: Dict[str, Any]) -> Tuple[int, float, Tuple[int, int, int, int, int, float, str]]:
            p = _extract_sort_price(it)
            return (0 if p is not None else 1, -p if p is not None else float("inf"), match_key(it))
        return sorted(items, key=desc_key)

    return sorted(items, key=match_key)


class ProductSearchService:
    def __init__(self, repo: ProductVectorRepository, llm_explain_fn=None) -> None:
        self.repo = repo
        self.llm_explain_fn = llm_explain_fn

    def search_products(
        self,
        query: str,
        top_k: int = 5,
        sort_by: SearchSortBy = "match",
        bypass_cache: bool = False,
        context_skus: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        started = time.perf_counter()
        q_upper = query.strip().upper()
        normalized_query = " ".join(query.strip().lower().split())
        norm_context_skus = _normalize_context_skus(context_skus)
        ctx_key = ",".join(norm_context_skus[:2])
        cache_key = (normalized_query, int(top_k), str(sort_by), ctx_key)

        if not bypass_cache:
            cached = _get_cached_search(cache_key)
            if cached is not None:
                cached["response_time_ms"] = round((time.perf_counter() - started) * 1000, 1)
                cached["cache_hit"] = True
                return cached

        has_compare = _has_compare_intent(query)
        compare_pair = _extract_compare_skus(query, context_skus=norm_context_skus)

        if has_compare and not compare_pair:
            elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
            payload: Dict[str, Any] = {
                "query": query,
                "sort_by": sort_by,
                "top_k": top_k,
                "query_spec_count": 0,
                "response_time_ms": elapsed_ms,
                "timing_ms": {"lexical": 0.0, "vector": 0.0, "total": elapsed_ms},
                "cache_hit": False,
                "exact_match_found": False,
                "fallback_broad_search": False,
                "compare_intent": True,
                "notice": "Please specify two product SKUs to compare (e.g., ISOSO532PG vs ISOC532PG).",
                "compared_skus": [],
                "comparison": [],
                "differences_count": 0,
                "results": [],
            }
            if not bypass_cache:
                _set_cached_search(cache_key, payload)
            return payload

        if compare_pair:
            sku_a, sku_b = compare_pair
            t_cmp = time.perf_counter()
            cmp_data = self.compare_models(sku_a, sku_b)
            cmp_ms = round((time.perf_counter() - t_cmp) * 1000, 1)

            cmp_results: List[Dict[str, Any]] = []
            for sku in (sku_a, sku_b):
                hits = _lexical_hits_from_collection(self.repo, query=sku, limit=1, allow_token_scan=False)
                meta = (hits[0].get("metadata") if hits else {}) or {}
                doc_text = str((hits[0].get("document") if hits else "") or "")
                specs = _extract_specs_from_meta(meta)
                cmp_results.append(
                    {
                        "product_name": meta.get("product_name", sku),
                        "sku": sku,
                        "model_number": meta.get("model_number", sku),
                        "brand": meta.get("brand", ""),
                        "supplier": meta.get("supplier", "NHP"),
                        "specifications": specs,
                        "detected_specs_count": _count_populated_specs(specs),
                        "price_tiers": _extract_price_tiers_from_meta(meta, doc_text=doc_text),
                        "datasheet_url": meta.get("datasheet_url") or f"/api/products/{sku}/datasheet.pdf",
                        "is_exact_match": bool(hits),
                        "matched_count": 0,
                        "query_spec_count": 0,
                        "differences": [],
                        "match_explanation": f"Compared model {sku} in {sku_a} vs. {sku_b}.",
                        "distance": 0.01 if hits else None,
                    }
                )

            diff_rows = [r for r in cmp_data.get("comparison", []) if not r.get("same")]
            elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
            payload = {
                "query": query,
                "sort_by": sort_by,
                "top_k": top_k,
                "query_spec_count": 0,
                "response_time_ms": elapsed_ms,
                "timing_ms": {"lexical": cmp_ms, "vector": 0.0, "total": elapsed_ms},
                "cache_hit": False,
                "exact_match_found": all(r["is_exact_match"] for r in cmp_results),
                "fallback_broad_search": False,
                "compare_intent": True,
                "notice": None,
                "compared_skus": [sku_a, sku_b],
                "comparison": cmp_data.get("comparison", []),
                "differences_count": len(diff_rows),
                "results": cmp_results,
            }
            if not bypass_cache:
                _set_cached_search(cache_key, payload)
            return payload

        spec_filters = parse_query_specs(query)
        query_intents = _detect_query_intents(query)
        where_clause = _build_chroma_where(spec_filters)
        candidate_limit = min(max(top_k, 10), 16)

        t_lex_start = time.perf_counter()
        lexical_hits = _lexical_hits_from_collection(
            self.repo,
            query=query,
            limit=min(top_k, 10),
            allow_token_scan=False,
        )
        lex_ms = round((time.perf_counter() - t_lex_start) * 1000, 1)

        if not spec_filters and _looks_like_nonexistent_sku(query, lexical_hits):
            elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
            payload = {
                "query": query,
                "sort_by": sort_by,
                "top_k": top_k,
                "query_spec_count": 0,
                "response_time_ms": elapsed_ms,
                "timing_ms": {"lexical": lex_ms, "vector": 0.0, "total": elapsed_ms},
                "cache_hit": False,
                "exact_match_found": False,
                "fallback_broad_search": False,
                "compare_intent": False,
                "notice": f"SKU '{q_upper}' was not found in the catalogue.",
                "results": [],
            }
            if not bypass_cache:
                _set_cached_search(cache_key, payload)
            return payload

        first_lex_sku = (
            str((lexical_hits[0].get("metadata") or {}).get("sku") or "").strip().upper()
            if lexical_hits
            else ""
        )
        exact_sku_only = (
            not spec_filters
            and len(lexical_hits) == 1
            and bool(lexical_hits[0].get("exact_lexical"))
            and bool(q_upper)
            and first_lex_sku == q_upper
            and re.fullmatch(r"[A-Z0-9._-]{3,}", q_upper) is not None
        )

        if exact_sku_only:
            raw_hits = []
            fallback_used = False
            vec_ms = 0.0
        else:
            t_vec_start = time.perf_counter()
            fallback_used = False
            if where_clause:
                raw_hits = self.repo.search(
                    query=query,
                    top_k=candidate_limit,
                    where_filter=where_clause,
                )
                if not raw_hits:
                    raw_hits = self.repo.search(
                        query=query,
                        top_k=min(top_k, 10),
                        where_filter=None,
                    )
                    fallback_used = True
            else:
                raw_hits = self.repo.search(
                    query=query,
                    top_k=candidate_limit,
                    where_filter=None,
                )
            vec_ms = round((time.perf_counter() - t_vec_start) * 1000, 1)

            if not raw_hits and not lexical_hits:
                t_scan_start = time.perf_counter()
                extra_lex = _lexical_hits_from_collection(
                    self.repo,
                    query=query,
                    limit=min(top_k, 10),
                    allow_token_scan=True,
                )
                lex_ms = round(lex_ms + (time.perf_counter() - t_scan_start) * 1000, 1)
                lexical_hits = extra_lex

        combined_hits = lexical_hits + list(raw_hits or [])

        candidates: List[Dict[str, Any]] = []
        seen_skus = set()

        for hit in combined_hits:
            meta = hit.get("metadata") or {}
            sku = meta.get("sku") or hit.get("chunk_id")
            if not sku or sku in seen_skus:
                continue
            seen_skus.add(sku)

            doc_text = str(hit.get("document") or hit.get("text") or "")
            specs = _extract_specs_from_meta(meta)
            detected_specs_count = _count_populated_specs(specs)
            price_tiers = _extract_price_tiers_from_meta(meta, doc_text=doc_text)
            is_exact_spec, matched_pts, diffs = _evaluate_match(specs, spec_filters)
            is_exact_lexical = bool(hit.get("exact_lexical"))

            is_exact_match = is_exact_spec if spec_filters else is_exact_lexical

            if matched_pts and not diffs:
                explanation = f"Matches specifications: {', '.join(matched_pts)}."
            elif diffs:
                explanation = (
                    f"Closest alternative (not an exact match). Differences: {'; '.join(diffs)}."
                )
            elif is_exact_lexical:
                explanation = "Exact SKU or product name match in catalogue."
            else:
                explanation = "Semantically relevant to the product description and specifications."

            candidates.append(
                {
                    "product_name": meta.get("product_name", ""),
                    "sku": sku,
                    "model_number": meta.get("model_number", ""),
                    "brand": meta.get("brand", ""),
                    "supplier": meta.get("supplier", "NHP"),
                    "specifications": specs,
                    "detected_specs_count": detected_specs_count,
                    "price_tiers": price_tiers,
                    "datasheet_url": meta.get("datasheet_url") or None,
                    "is_exact_match": is_exact_match,
                    "matched_count": len(matched_pts),
                    "query_spec_count": len(spec_filters),
                    "differences": diffs,
                    "match_explanation": explanation,
                    "distance": hit.get("distance"),
                    "_exact_lexical": is_exact_lexical,
                }
            )

        sorted_candidates = _sort_search_items(
            candidates,
            sort_by=sort_by,
            query_intents=query_intents,
        )
        items = [
            {k: v for k, v in item.items() if not k.startswith("_")}
            for item in sorted_candidates[:top_k]
        ]

        has_exact = any(item["is_exact_match"] for item in items)
        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)

        payload = {
            "query": query,
            "sort_by": sort_by,
            "top_k": top_k,
            "query_spec_count": len(spec_filters),
            "response_time_ms": elapsed_ms,
            "timing_ms": {"lexical": lex_ms, "vector": vec_ms, "total": elapsed_ms},
            "cache_hit": False,
            "exact_match_found": has_exact,
            "fallback_broad_search": fallback_used,
            "compare_intent": False,
            "notice": (
                None
                if has_exact
                else "No exact match was found for all specifications; closest alternatives are shown along with their differences."
            ),
            "results": items,
        }

        if not bypass_cache:
            _set_cached_search(cache_key, payload)

        return payload

    def compare_models(self, sku_a: str, sku_b: str) -> Dict[str, Any]:
        chunks_a = self.repo.get_chunks_by_sku(sku_a)
        chunks_b = self.repo.get_chunks_by_sku(sku_b)

        meta_a: Dict[str, Any] = {}
        text_parts_a: List[str] = []
        for ch in chunks_a or []:
            if isinstance(ch, dict):
                meta_a.update(ch.get("metadata") or {})
                txt = ch.get("text") or ch.get("document") or ""
                if txt:
                    text_parts_a.append(str(txt))

        meta_b: Dict[str, Any] = {}
        text_parts_b: List[str] = []
        for ch in chunks_b or []:
            if isinstance(ch, dict):
                meta_b.update(ch.get("metadata") or {})
                txt = ch.get("text") or ch.get("document") or ""
                if txt:
                    text_parts_b.append(str(txt))

        doc_a = "\n".join(text_parts_a)
        doc_b = "\n".join(text_parts_b)

        specs_a = _extract_specs_from_meta(meta_a)
        specs_b = _extract_specs_from_meta(meta_b)
        tiers_a = _extract_price_tiers_from_meta(meta_a, doc_text=doc_a) or {}
        tiers_b = _extract_price_tiers_from_meta(meta_b, doc_text=doc_b) or {}

        fields = [
            ("product_name", meta_a.get("product_name", sku_a), meta_b.get("product_name", sku_b)),
            ("model_number", meta_a.get("model_number", sku_a), meta_b.get("model_number", sku_b)),
            ("brand", meta_a.get("brand", ""), meta_b.get("brand", "")),
            ("voltage", specs_a.get("voltage"), specs_b.get("voltage")),
            ("current_a", specs_a.get("current_a"), specs_b.get("current_a")),
            ("phases", specs_a.get("phases"), specs_b.get("phases")),
            ("breaking_ka", specs_a.get("breaking_ka"), specs_b.get("breaking_ka")),
            ("ip_rating", specs_a.get("ip_rating"), specs_b.get("ip_rating")),
            ("mounting", specs_a.get("mounting"), specs_b.get("mounting")),
            ("new_price", tiers_a.get("new_price"), tiers_b.get("new_price")),
            ("t3_price", tiers_a.get("t3_price"), tiers_b.get("t3_price")),
            ("t2_price", tiers_a.get("t2_price"), tiers_b.get("t2_price")),
            ("list_price", tiers_a.get("list_price"), tiers_b.get("list_price")),
            ("lowest_price", tiers_a.get("lowest_price"), tiers_b.get("lowest_price")),
            ("highest_price", tiers_a.get("highest_price"), tiers_b.get("highest_price")),
            ("tier_spread", tiers_a.get("tier_spread"), tiers_b.get("tier_spread")),
            (
                "datasheet_url",
                meta_a.get("datasheet_url") or f"/api/products/{sku_a}/datasheet.pdf",
                meta_b.get("datasheet_url") or f"/api/products/{sku_b}/datasheet.pdf",
            ),
        ]

        rows = [
            {
                "attribute": attr,
                sku_a: val_a,
                sku_b: val_b,
                "same": val_a == val_b,
            }
            for attr, val_a, val_b in fields
        ]

        return {
            "sku_a": sku_a,
            "sku_b": sku_b,
            "comparison": rows,
        }
