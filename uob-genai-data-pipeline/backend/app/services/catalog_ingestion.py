from pathlib import Path
import re
from typing import Any, Dict, List, Optional
from pypdf import PdfReader

from app.models.product import (
    MountingType,
    ProductChunk,
    ProductRecord,
    TechnicalSpec,
    build_record_key,
)


def extract_pdf_text(pdf_path: str | Path) -> str:
    path = Path(pdf_path)
    if not path.exists():
        return ""

    reader = PdfReader(str(path))
    pages: List[str] = []
    for page in reader.pages:
        extracted = page.extract_text() or ""
        cleaned = re.sub(r"\s+", " ", extracted).strip()
        if cleaned:
            pages.append(cleaned)
    return "\n".join(pages)


def normalize_voltage(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    compact = re.sub(r"\s+", "", raw).upper()
    return compact or None


def normalize_mounting(raw: Optional[str]) -> Optional[MountingType]:
    if not raw:
        return None
    lower = raw.lower()
    if "din" in lower and "rail" in lower:
        return "DIN_RAIL"
    if "panel" in lower:
        return "PANEL_MOUNT"
    if "surface" in lower:
        return "SURFACE_MOUNT"
    return "OTHER"


def extract_specs_from_text(text: str) -> TechnicalSpec:
    voltage_match = re.search(
        r"\b(\d+(?:\.\d+)?\s*(?:V\s*DC|V\s*AC|kV|V))\b", text, re.IGNORECASE
    )
    current_match = re.search(r"\b(\d+(?:\.\d+)?)\s*A\b", text)
    breaking_match = re.search(r"\b(\d+(?:\.\d+)?)\s*kA\b", text, re.IGNORECASE)
    ip_match = re.search(r"\b(IP\d{2}[A-Z]?)\b", text, re.IGNORECASE)

    phases: Optional[int] = None
    if re.search(r"\b(3[\s-]?phase|three[\s-]?phase|3P)\b", text, re.IGNORECASE):
        phases = 3
    elif re.search(r"\b(1[\s-]?phase|single[\s-]?phase|1P)\b", text, re.IGNORECASE):
        phases = 1

    mounting: Optional[MountingType] = None
    if re.search(r"\bDIN[\s-]?rail\b", text, re.IGNORECASE):
        mounting = "DIN_RAIL"
    elif re.search(r"\bpanel[\s-]?mount\b", text, re.IGNORECASE):
        mounting = "PANEL_MOUNT"
    elif re.search(r"\bsurface[\s-]?mount\b", text, re.IGNORECASE):
        mounting = "SURFACE_MOUNT"

    voltage_raw = voltage_match.group(1).strip() if voltage_match else None
    return TechnicalSpec(
        voltage_raw=voltage_raw,
        voltage_norm=normalize_voltage(voltage_raw),
        current_a=float(current_match.group(1)) if current_match else None,
        phases=phases,
        breaking_ka=float(breaking_match.group(1)) if breaking_match else None,
        ip_rating=ip_match.group(1).upper() if ip_match else None,
        mounting=mounting,
    )


def chunk_words(text: str, chunk_size: int = 180, overlap: int = 30) -> List[str]:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be > 0")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must be >= 0 and < chunk_size")

    words = text.split()
    if not words:
        return []

    chunks: List[str] = []
    step = chunk_size - overlap
    start = 0
    while start < len(words):
        end = start + chunk_size
        chunks.append(" ".join(words[start:end]))
        if end >= len(words):
            break
        start += step
    return chunks


def _format_price_tiers_line(
    new_price: Optional[float],
    t3_price: Optional[float],
    t2_price: Optional[float],
    list_price: Optional[float],
    lowest_price: Optional[float],
    highest_price: Optional[float],
    lowest_tier: Optional[str],
    highest_tier: Optional[str],
    tier_spread: Optional[float],
) -> str:
    parts: List[str] = []
    if new_price is not None:
        parts.append(f"New Price: {new_price:,.2f}")
    if t3_price is not None:
        parts.append(f"T3: {t3_price:,.2f}")
    if t2_price is not None:
        parts.append(f"T2: {t2_price:,.2f}")
    if list_price is not None:
        parts.append(f"List Price: {list_price:,.2f}")

    if not parts:
        return "Price Tiers: N/A"

    summary = " | ".join(parts)
    if lowest_price is not None and highest_price is not None:
        summary += (
            f" (Lowest: {lowest_tier or 'N/A'} {lowest_price:,.2f}, "
            f"Highest: {highest_tier or 'N/A'} {highest_price:,.2f}, "
            f"Spread: {(tier_spread or 0.0):,.2f})"
        )
    return summary


def build_product_chunks(
    product: ProductRecord,
    chunk_size: int = 180,
    overlap: int = 30,
) -> List[ProductChunk]:
    merged_specs = product.specs.model_copy(deep=True)
    inferred = extract_specs_from_text(
        f"{product.name} {product.description} {product.datasheet_text}"
    )

    if not merged_specs.voltage_raw:
        merged_specs.voltage_raw = inferred.voltage_raw
    merged_specs.voltage_norm = normalize_voltage(
        merged_specs.voltage_norm or merged_specs.voltage_raw
    )
    if merged_specs.current_a is None:
        merged_specs.current_a = inferred.current_a
    if merged_specs.phases is None:
        merged_specs.phases = inferred.phases
    if merged_specs.breaking_ka is None:
        merged_specs.breaking_ka = inferred.breaking_ka
    if not merged_specs.ip_rating:
        merged_specs.ip_rating = inferred.ip_rating
    if not merged_specs.mounting:
        merged_specs.mounting = inferred.mounting
    else:
        merged_specs.mounting = normalize_mounting(merged_specs.mounting)

    record_key = product.record_key or build_record_key(
        sku=product.sku,
        brand=product.brand,
        supplier=product.supplier,
        variant_index=product.variant_index,
    )
    tiers = product.get_price_tiers()
    price_line = _format_price_tiers_line(
        new_price=tiers.new_price,
        t3_price=tiers.t3_price,
        t2_price=tiers.t2_price,
        list_price=tiers.list_price,
        lowest_price=tiers.lowest_price,
        highest_price=tiers.highest_price,
        lowest_tier=tiers.lowest_tier,
        highest_tier=tiers.highest_tier,
        tier_spread=tiers.tier_spread,
    )

    spec_summary = (
        f"Product: {product.name} | SKU: {product.sku} | Model: {product.model_number} | "
        f"Brand: {product.brand} | Supplier: {product.supplier} | "
        f"Voltage: {merged_specs.voltage_raw or 'N/A'} | "
        f"Current: {merged_specs.current_a if merged_specs.current_a is not None else 'N/A'}A | "
        f"Phases: {merged_specs.phases if merged_specs.phases is not None else 'N/A'} | "
        f"Breaking: {merged_specs.breaking_ka if merged_specs.breaking_ka is not None else 'N/A'}kA | "
        f"IP: {merged_specs.ip_rating or 'N/A'} | "
        f"Mounting: {merged_specs.mounting or 'N/A'} | "
        f"{price_line}"
    )
    full_corpus = "\n".join(
        part for part in [spec_summary, product.description, product.datasheet_text] if part
    )
    pieces = chunk_words(full_corpus, chunk_size=chunk_size, overlap=overlap)

    base_metadata: Dict[str, Any] = {
        "record_kind": product.record_kind,
        "record_key": record_key,
        "sku": product.sku,
        "model_number": product.model_number,
        "product_name": product.name,
        "brand": product.brand,
        "supplier": product.supplier,
        "category": product.category or "general",
        "datasheet_url": product.datasheet_url or "",
        "voltage_raw": merged_specs.voltage_raw or "",
        "voltage_norm": merged_specs.voltage_norm or "",
        "current_a": merged_specs.current_a if merged_specs.current_a is not None else -1.0,
        "phases": merged_specs.phases if merged_specs.phases is not None else -1,
        "breaking_ka": merged_specs.breaking_ka if merged_specs.breaking_ka is not None else -1.0,
        "ip_rating": merged_specs.ip_rating or "",
        "mounting": merged_specs.mounting or "",
        "new_price": tiers.new_price if tiers.new_price is not None else -1.0,
        "t3_price": tiers.t3_price if tiers.t3_price is not None else -1.0,
        "t2_price": tiers.t2_price if tiers.t2_price is not None else -1.0,
        "list_price": tiers.list_price if tiers.list_price is not None else -1.0,
        "lowest_price": tiers.lowest_price if tiers.lowest_price is not None else -1.0,
        "highest_price": tiers.highest_price if tiers.highest_price is not None else -1.0,
        "lowest_tier": tiers.lowest_tier or "",
        "highest_tier": tiers.highest_tier or "",
        "tier_spread": tiers.tier_spread if tiers.tier_spread is not None else -1.0,
    }

    return [
        ProductChunk(
            chunk_id=f"{record_key}::chunk_{idx}",
            record_kind=product.record_kind,
            record_key=record_key,
            sku=product.sku,
            model_number=product.model_number,
            product_name=product.name,
            brand=product.brand,
            supplier=product.supplier,
            chunk_index=idx,
            text=piece,
            metadata={**base_metadata, "chunk_index": idx},
        )
        for idx, piece in enumerate(pieces)
    ]
