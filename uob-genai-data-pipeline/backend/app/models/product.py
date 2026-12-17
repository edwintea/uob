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

    @model_validator(mode="after")
    def _ensure_dynamic_datasheet_url(self) -> "ProductRecord":
        current = (self.datasheet_url or "").strip()
        if not current or "example.com" in current.lower():
            self.datasheet_url = build_dynamic_datasheet_url(
                sku=self.sku,
                model_number=self.model_number,
            )
        return self


class ProductChunk(BaseModel):
    chunk_id: str
    record_kind: RecordKind = NHP_PRODUCT_KIND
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
