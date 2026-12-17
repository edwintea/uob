import hashlib
import os
import re
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import quote
from pydantic import BaseModel, Field, field_validator, model_validator

RecordKind = Literal["RAG_DOC", "NHP_PRODUCT"]
NHP_PRODUCT_KIND: RecordKind = "NHP_PRODUCT"
MatchType = Literal["EXACT_MATCH", "ALTERNATIVE", "SEMANTIC_MATCH"]
MountingType = Literal["DIN_RAIL", "PANEL_MOUNT", "SURFACE_MOUNT", "OTHER"]


def slugify_sku(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", (value or "").strip()).strip("-")
    return cleaned.lower() or "unknown-product"


def build_record_key(
    sku: str,
    brand: str = "NHP",
    supplier: str = "NHP",
    variant_index: Optional[int] = None,
) -> str:
    """
    Membentuk kunci unik agar SKU berulang pada katalog NHP tidak saling menimpa
    saat di-upsert.
    """
    base = (
        f"{(supplier or 'NHP').strip().upper()}|"
        f"{(brand or 'NHP').strip().upper()}|"
        f"{(sku or '').strip().upper()}"
    )
    if variant_index is not None:
        base = f"{base}|#{variant_index}"
    digest = hashlib.sha1(base.encode("utf-8")).hexdigest()[:10]
    return f"{slugify_sku(sku)}-{digest}"


def build_dynamic_datasheet_url(
    sku: str,
    model_number: Optional[str] = None,
    base_url: Optional[str] = None,
    api_base_url: Optional[str] = None,
) -> str:
    """
    Membangun URL datasheet secara dinamis tanpa domain placeholder.
    Prioritas:
      1. base_url / NHP_DATASHEET_BASE_URL -> {base_url}/{slug}.pdf
      2. api_base_url / PUBLIC_API_BASE_URL -> {api_base_url}/api/products/{sku}/datasheet.pdf
      3. Fallback relatif -> /api/products/{sku}/datasheet.pdf
    """
    slug = slugify_sku(sku or model_number or "unknown-product")
    encoded_sku = quote((sku or model_number or "unknown-product").strip(), safe="")

    resolved_base = (base_url or os.getenv("NHP_DATASHEET_BASE_URL", "")).strip()
    if resolved_base:
        return f"{resolved_base.rstrip('/')}/{slug}.pdf"

    resolved_api = (api_base_url or os.getenv("PUBLIC_API_BASE_URL", "")).strip()
    if resolved_api:
        return f"{resolved_api.rstrip('/')}/api/products/{encoded_sku}/datasheet.pdf"

    return f"/api/products/{encoded_sku}/datasheet.pdf"


def _to_optional_float(val: Any) -> Optional[float]:
    if val is None or val == "" or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        num = float(val)
        return round(num, 4) if (num == num and abs(num) != float("inf")) else None
    text = str(val).strip().replace("$", "").replace(",", "")
    if not text or text.lower() in ("none", "null", "nan", "nat"):
        return None
    try:
        num = float(text)
        return round(num, 4) if (num == num and abs(num) != float("inf")) else None
    except (TypeError, ValueError):
        return None


class PriceTierInfo(BaseModel):
    new_price: Optional[float] = None
    t3_price: Optional[float] = None
    t2_price: Optional[float] = None
    list_price: Optional[float] = None
    lowest_price: Optional[float] = None
    highest_price: Optional[float] = None
    lowest_tier: Optional[str] = None
    highest_tier: Optional[str] = None
    tier_spread: Optional[float] = None

    @model_validator(mode="before")
    @classmethod
    def _normalize_tier_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        payload = dict(data)
        alias_map = {
            "new_price": ["new_price", "New Price"],
            "t3_price": ["t3_price", "T3", "T3 Price"],
            "t2_price": ["t2_price", "T2", "T2 Price"],
            "list_price": ["list_price", "List Price"],
            "lowest_price": ["lowest_price"],
            "highest_price": ["highest_price"],
            "tier_spread": ["tier_spread"],
        }
        for target, keys in alias_map.items():
            if payload.get(target) is None:
                for k in keys:
                    if k in payload and payload[k] is not None:
                        payload[target] = _to_optional_float(payload[k])
                        break
            else:
                payload[target] = _to_optional_float(payload[target])
        return payload

    def with_computed_summary(self) -> "PriceTierInfo":
        tier_pairs = [
            ("New Price", self.new_price),
            ("T3", self.t3_price),
            ("T2", self.t2_price),
            ("List Price", self.list_price),
        ]
        valid = [
            (label, float(val))
            for label, val in tier_pairs
            if val is not None and float(val) >= 0.0
        ]
        if not valid:
            return self.model_copy(
                update={
                    "lowest_price": None,
                    "highest_price": None,
                    "lowest_tier": None,
                    "highest_tier": None,
                    "tier_spread": None,
                }
            )

        lowest_label, lowest_val = min(valid, key=lambda item: item[1])
        highest_label, highest_val = max(valid, key=lambda item: item[1])
        return self.model_copy(
            update={
                "lowest_price": round(lowest_val, 2),
                "highest_price": round(highest_val, 2),
                "lowest_tier": lowest_label,
                "highest_tier": highest_label,
                "tier_spread": round(highest_val - lowest_val, 2),
            }
        )


# Alias agar pemanggil lama atau baru tetap kompatibel
PriceTierSpec = PriceTierInfo


class TechnicalSpec(BaseModel):
    voltage_raw: Optional[str] = None         # misal: "450V", "24V DC"
    voltage_norm: Optional[str] = None        # misal: "450V", "24VDC"
    current_a: Optional[float] = None         # misal: 32.0
    phases: Optional[int] = None              # 1 atau 3
    breaking_ka: Optional[float] = None       # misal: 10.0
    ip_rating: Optional[str] = None           # misal: "IP56"
    mounting: Optional[MountingType] = None
    extra: Dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _normalize_legacy_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        payload = dict(data)
        legacy_voltage = payload.get("voltage")

        if not payload.get("voltage_raw") and legacy_voltage is not None:
            payload["voltage_raw"] = str(legacy_voltage)

        if not payload.get("voltage_norm"):
            raw_v = payload.get("voltage_raw")
            if raw_v:
                payload["voltage_norm"] = "".join(str(raw_v).split()).upper()

        return payload

    @field_validator("mounting", mode="before")
    @classmethod
    def _normalize_mounting(cls, value: Any) -> Any:
        if value is None or value == "":
            return None
        if isinstance(value, str):
            cleaned = value.strip().lower().replace("-", " ").replace("_", " ")
            if "din" in cleaned and "rail" in cleaned:
                return "DIN_RAIL"
            if "panel" in cleaned:
                return "PANEL_MOUNT"
            if "surface" in cleaned:
                return "SURFACE_MOUNT"
            return "OTHER"
        return value


class ProductRecord(BaseModel):
    sku: str = Field(..., min_length=1)
    model_number: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    brand: str = "NHP"
    supplier: str = "NHP"
    record_kind: RecordKind = NHP_PRODUCT_KIND
    category: Optional[str] = None
    description: str = ""
    datasheet_url: Optional[str] = None
    datasheet_text: str = ""
    specs: TechnicalSpec = Field(default_factory=TechnicalSpec)

    # Kolom harga pada katalog NHP (perbandingan antar price tier dalam record)
    new_price: Optional[float] = None
    t3_price: Optional[float] = None
    t2_price: Optional[float] = None
    list_price: Optional[float] = None
    price_tiers: Optional[PriceTierInfo] = None
    variant_index: Optional[int] = None
    record_key: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def _normalize_price_inputs(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        payload = dict(data)

        nested_tiers = payload.get("price_tiers")
        if isinstance(nested_tiers, dict):
            for field_name, alias_keys in {
                "new_price": ["new_price", "New Price"],
                "t3_price": ["t3_price", "T3"],
                "t2_price": ["t2_price", "T2"],
                "list_price": ["list_price", "List Price"],
            }.items():
                if payload.get(field_name) is None:
                    for ak in alias_keys:
                        if ak in nested_tiers and nested_tiers[ak] is not None:
                            payload[field_name] = nested_tiers[ak]
                            break

        alias_map = {
            "new_price": ["new_price", "New Price"],
            "t3_price": ["t3_price", "T3"],
            "t2_price": ["t2_price", "T2"],
            "list_price": ["list_price", "List Price"],
        }
        for target, keys in alias_map.items():
            if payload.get(target) is None:
                for k in keys:
                    if k in payload and payload[k] is not None:
                        payload[target] = _to_optional_float(payload[k])
                        break
            else:
                payload[target] = _to_optional_float(payload[target])
        return payload

    @model_validator(mode="after")
    def _finalize_record_defaults(self) -> "ProductRecord":
        current = (self.datasheet_url or "").strip()
        if not current or "example.com" in current.lower():
            self.datasheet_url = build_dynamic_datasheet_url(
                sku=self.sku,
                model_number=self.model_number,
            )
        if not self.record_key:
            self.record_key = build_record_key(
                sku=self.sku,
                brand=self.brand,
                supplier=self.supplier,
                variant_index=self.variant_index,
            )
        computed = self.get_price_tiers()
        has_any_tier = any(
            v is not None
            for v in (
                computed.new_price,
                computed.t3_price,
                computed.t2_price,
                computed.list_price,
            )
        )
        self.price_tiers = computed if has_any_tier else None
        return self

    def get_price_tiers(self) -> PriceTierInfo:
        base_info = PriceTierInfo(
            new_price=self.new_price,
            t3_price=self.t3_price,
            t2_price=self.t2_price,
            list_price=self.list_price,
        )
        return base_info.with_computed_summary()


class ProductChunk(BaseModel):
    chunk_id: str
    record_kind: RecordKind = NHP_PRODUCT_KIND
    record_key: Optional[str] = None
    sku: str
    model_number: str
    product_name: str
    brand: str
    supplier: str
    chunk_index: int
    text: str
    metadata: Dict[str, Any]


class ProductSearchItem(BaseModel):
    product_name: str
    sku: str
    model_number: str
    brand: str
    supplier: str
    specifications: TechnicalSpec
    price_tiers: Optional[PriceTierInfo] = None
    datasheet_url: Optional[str] = None
    match_type: MatchType = "SEMANTIC_MATCH"
    is_exact_match: bool = False
    differences: List[str] = Field(default_factory=list)
    match_explanation: str
    distance: Optional[float] = None


class ProductSearchResponse(BaseModel):
    query: str
    response_time_ms: float
    exact_match_found: bool
    fallback_broad_search: bool = False
    notice: Optional[str] = None
    results: List[ProductSearchItem]


class ModelComparisonRow(BaseModel):
    attribute: str
    model_a: Any = None
    model_b: Any = None
    same: bool


class ModelCompareResponse(BaseModel):
    sku_a: str
    sku_b: str
    comparison: List[ModelComparisonRow]
