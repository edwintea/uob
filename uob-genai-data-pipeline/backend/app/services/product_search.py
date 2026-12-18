import math
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from app.repositories.product_repo import ProductVectorRepository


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
    if value in (None, "", -1, "-1"):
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
    if value in (None, "", -1, "-1"):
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
            [r"\bnew[_\s-]*price\s*[:=]?\s*\$?\s*([0-9]+(?:\.[0-9]+)?)", r"\bNew Price\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)"],
        )

    t3_price = _clean_price_numeric(meta.get("t3_price"))
    if t3_price is None:
        t3_price = _extract_price_from_text(
            doc_text,
            [r"\bt3[_\s-]*price\s*[:=]?\s*\$?\s*([0-9]+(?:\.[0-9]+)?)", r"\bT3\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)"],
        )

    t2_price = _clean_price_numeric(meta.get("t2_price"))
    if t2_price is None:
        t2_price = _extract_price_from_text(
            doc_text,
            [r"\bt2[_\s-]*price\s*[:=]?\s*\$?\s*([0-9]+(?:\.[0-9]+)?)", r"\bT2\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)"],
        )

    list_price = _clean_price_numeric(meta.get("list_price"))
    if list_price is None:
        list_price = _extract_price_from_text(
            doc_text,
            [r"\blist[_\s-]*price\s*[:=]?\s*\$?\s*([0-9]+(?:\.[0-9]+)?)", r"\bList Price\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)"],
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


def _lexical_hits_from_collection(repo: Any, query: str, limit: int = 20) -> List[Dict[str, Any]]:
    """Best-effort SKU / product_name lexical match against Chroma collection."""
    q_norm = " ".join(query.lower().split())
    if not q_norm:
        return []
    tokens = [t for t in re.findall(r"[a-z0-9]+", q_norm) if len(t) >= 2]
    if not tokens:
        return []

    collection = getattr(repo, "collection", None)
    if collection is None or not hasattr(collection, "get"):
        return []

    try:
        got = collection.get(
            where={"record_kind": "NHP_PRODUCT"},
            limit=2000,
            include=["metadatas", "documents"],
        )
    except Exception:
        try:
            got = collection.get(limit=2000, include=["metadatas", "documents"])
        except Exception:
            return []

    ids = (got or {}).get("ids") or []
    metas = (got or {}).get("metadatas") or []
    docs = (got or {}).get("documents") or []

    scored: List[Tuple[float, Dict[str, Any]]] = []
    for idx, meta in enumerate(metas):
        if not isinstance(meta, dict):
            continue
        sku = str(meta.get("sku") or "").strip()
        name = str(meta.get("product_name") or "").strip()
        doc = str(docs[idx] if idx < len(docs) else "")
        hay = f"{sku} {name} {doc}".lower()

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
                        "document": doc,
                        "distance": round(max(0.01, 1.0 / score), 4),
                        "exact_lexical": score >= 50.0,
                    },
                )
            )

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in scored[:limit]]


class ProductSearchService:
    def __init__(self, repo: ProductVectorRepository, llm_explain_fn=None) -> None:
        self.repo = repo
        self.llm_explain_fn = llm_explain_fn

    def search_products(self, query: str, top_k: int = 5) -> Dict[str, Any]:
        started = time.perf_counter()
        spec_filters = parse_query_specs(query)
        where_clause = _build_chroma_where(spec_filters)

        lexical_hits = _lexical_hits_from_collection(self.repo, query=query, limit=top_k * 2)

        raw_hits = self.repo.search(query=query, top_k=max(top_k * 2, 10), where_filter=where_clause)
        fallback_used = False
        if not raw_hits and where_clause:
            raw_hits = self.repo.search(query=query, top_k=max(top_k * 2, 10), where_filter=None)
            fallback_used = True

        combined_hits = lexical_hits + list(raw_hits or [])

        by_sku: Dict[str, Dict[str, Any]] = {}
        for hit in combined_hits:
            meta = hit.get("metadata") or {}
            sku = meta.get("sku") or hit.get("chunk_id")
            if not sku or sku in by_sku:
                continue

            doc_text = str(hit.get("document") or hit.get("text") or "")
            specs = _extract_specs_from_meta(meta)
            price_tiers = _extract_price_tiers_from_meta(meta, doc_text=doc_text)
            is_exact_spec, matched_pts, diffs = _evaluate_match(specs, spec_filters)
            is_exact_lexical = bool(hit.get("exact_lexical"))

            if spec_filters:
                is_exact_match = is_exact_spec
            else:
                is_exact_match = is_exact_lexical

            if self.llm_explain_fn and (matched_pts or diffs):
                try:
                    explanation = self.llm_explain_fn(
                        query=query,
                        product_name=meta.get("product_name", ""),
                        specs=specs,
                        matched_points=matched_pts,
                        differences=diffs,
                    )
                except Exception:
                    explanation = ""
            else:
                explanation = ""

            if not explanation:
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

            by_sku[sku] = {
                "product_name": meta.get("product_name", ""),
                "sku": sku,
                "model_number": meta.get("model_number", ""),
                "brand": meta.get("brand", ""),
                "supplier": meta.get("supplier", "NHP"),
                "specifications": specs,
                "price_tiers": price_tiers,
                "datasheet_url": meta.get("datasheet_url") or None,
                "is_exact_match": is_exact_match,
                "differences": diffs,
                "match_explanation": explanation,
                "distance": hit.get("distance"),
            }
            if len(by_sku) >= top_k:
                break

        items = list(by_sku.values())
        has_exact = any(item["is_exact_match"] for item in items)
        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)

        return {
            "query": query,
            "response_time_ms": elapsed_ms,
            "exact_match_found": has_exact,
            "fallback_broad_search": fallback_used,
            "notice": (
                None
                if has_exact
                else "No exact match was found for all specifications; closest alternatives are shown along with their differences."
            ),
            "results": items,
        }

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

        specs_a = _extract_specs_from_meta(meta_a)
        specs_b = _extract_specs_from_meta(meta_b)

        tiers_a = _extract_price_tiers_from_meta(meta_a, doc_text=" ".join(text_parts_a)) or {}
        tiers_b = _extract_price_tiers_from_meta(meta_b, doc_text=" ".join(text_parts_b)) or {}

        val_a_map = {
            "product_name": meta_a.get("product_name"),
            "model_number": meta_a.get("model_number"),
            "brand": meta_a.get("brand"),
            "voltage": specs_a["voltage"],
            "current_a": specs_a["current_a"],
            "phases": specs_a["phases"],
            "breaking_ka": specs_a["breaking_ka"],
            "ip_rating": specs_a["ip_rating"],
            "mounting": specs_a["mounting"],
            "new_price": tiers_a.get("new_price"),
            "t3_price": tiers_a.get("t3_price"),
            "t2_price": tiers_a.get("t2_price"),
            "list_price": tiers_a.get("list_price"),
            "lowest_price": tiers_a.get("lowest_price"),
            "highest_price": tiers_a.get("highest_price"),
            "tier_spread": tiers_a.get("tier_spread"),
            "datasheet_url": meta_a.get("datasheet_url"),
        }
        val_b_map = {
            "product_name": meta_b.get("product_name"),
            "model_number": meta_b.get("model_number"),
            "brand": meta_b.get("brand"),
            "voltage": specs_b["voltage"],
            "current_a": specs_b["current_a"],
            "phases": specs_b["phases"],
            "breaking_ka": specs_b["breaking_ka"],
            "ip_rating": specs_b["ip_rating"],
            "mounting": specs_b["mounting"],
            "new_price": tiers_b.get("new_price"),
            "t3_price": tiers_b.get("t3_price"),
            "t2_price": tiers_b.get("t2_price"),
            "list_price": tiers_b.get("list_price"),
            "lowest_price": tiers_b.get("lowest_price"),
            "highest_price": tiers_b.get("highest_price"),
            "tier_spread": tiers_b.get("tier_spread"),
            "datasheet_url": meta_b.get("datasheet_url"),
        }

        fields = [
            "product_name",
            "model_number",
            "brand",
            "voltage",
            "current_a",
            "phases",
            "breaking_ka",
            "ip_rating",
            "mounting",
            "new_price",
            "t3_price",
            "t2_price",
            "list_price",
            "lowest_price",
            "highest_price",
            "tier_spread",
            "datasheet_url",
        ]
        comparison = [
            {
                "attribute": field,
                "model_a": val_a_map[field],
                "model_b": val_b_map[field],
                "same": val_a_map[field] == val_b_map[field],
            }
            for field in fields
        ]

        return {
            "sku_a": sku_a,
            "sku_b": sku_b,
            "comparison": comparison,
        }
