import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import load_workbook

from app.models.product import (
    MountingType,
    NHP_PRODUCT_KIND,
    PriceTierSpec,
    ProductChunk,
    ProductRecord,
    RecordKind,
    TechnicalSpec,
    build_record_key,
)


def resolve_record_kind(chunks: List[ProductChunk], fallback: RecordKind) -> RecordKind:
    for chunk in chunks:
        if isinstance(chunk, ProductChunk):
            if chunk.record_kind:
                return chunk.record_kind
            meta_kind = (chunk.metadata or {}).get("record_kind")
            if meta_kind in ("RAG_DOC", "NHP_PRODUCT"):
                return meta_kind
        elif isinstance(chunk, dict):
            kind = chunk.get("record_kind") or (chunk.get("metadata") or {}).get("record_kind")
            if kind in ("RAG_DOC", "NHP_PRODUCT"):
                return kind
    return fallback


def _clean_cell_str(val: Any, default: str = "") -> str:
    if val is None:
        return default
    if isinstance(val, float) and math.isnan(val):
        return default
    text = str(val).strip()
    if not text or text.lower() in ("none", "null", "nan", "nat"):
        return default
    return text


def _clean_cell_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        fval = float(val)
        if math.isnan(fval) or math.isinf(fval) or fval < 0.0:
            return None
        return fval
    text = str(val).strip().replace("$", "").replace(",", "")
    if not text:
        return None
    try:
        fval = float(text)
        if math.isnan(fval) or math.isinf(fval) or fval < 0.0:
            return None
        return fval
    except ValueError:
        return None


def _normalize_voltage(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    compact = re.sub(r"\s+", "", raw).upper()
    return compact or None


def _normalize_mounting(raw: Optional[str]) -> Optional[MountingType]:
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


def _extract_specs_from_text(text: str) -> TechnicalSpec:
    if not text:
        return TechnicalSpec()

    voltage_match = re.search(
        r"\b(\d+(?:\.\d+)?\s*(?:V\s*DC|V\s*AC|VAC|VDC|kV|V))\b",
        text,
        re.IGNORECASE,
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
    if re.search(r"\bDIN[\s_-]?rail\b", text, re.IGNORECASE):
        mounting = "DIN_RAIL"
    elif re.search(r"\bpanel[\s_-]?mount(?:ing)?\b", text, re.IGNORECASE):
        mounting = "PANEL_MOUNT"
    elif re.search(r"\bsurface[\s_-]?mount(?:ing)?\b", text, re.IGNORECASE):
        mounting = "SURFACE_MOUNT"

    voltage_raw = voltage_match.group(1).strip() if voltage_match else None
    return TechnicalSpec(
        voltage_raw=voltage_raw,
        voltage_norm=_normalize_voltage(voltage_raw),
        current_a=float(current_match.group(1)) if current_match else None,
        phases=phases,
        breaking_ka=float(breaking_match.group(1)) if breaking_match else None,
        ip_rating=ip_match.group(1).upper() if ip_match else None,
        mounting=mounting,
    )


def parse_xlsx_path_records(
    file_path: Path,
    sheet_name: str,
    record_kind: str = NHP_PRODUCT_KIND,
) -> List[ProductRecord]:
    try:
        wb = load_workbook(filename=str(file_path), read_only=True, data_only=True)
    except Exception as exc:
        raise ValueError(f"Invalid .xlsx workbook: {exc}") from exc

    try:
        if not wb.sheetnames:
            raise ValueError("Excel workbook contains no sheets")

        requested_sheet = (sheet_name or "").strip()
        target_sheet = requested_sheet if requested_sheet else wb.sheetnames[0]
        if target_sheet not in wb.sheetnames:
            raise ValueError(
                f"Sheet '{target_sheet}' not found. Available sheets: {wb.sheetnames}"
            )

        ws = wb[target_sheet]
        rows_iter = ws.iter_rows(values_only=True)
        try:
            header_row = next(rows_iter)
        except StopIteration:
            return []

        col_map: Dict[str, int] = {}
        for idx, cell in enumerate(header_row):
            header_label = _clean_cell_str(cell)
            if header_label:
                col_map[header_label.lower()] = idx

        def get_col(row_vals: Tuple[Any, ...], *candidates: str) -> Any:
            for cand in candidates:
                col_idx = col_map.get(cand.lower())
                if col_idx is not None and col_idx < len(row_vals):
                    return row_vals[col_idx]
            return None

        resolved_kind: RecordKind = (
            "NHP_PRODUCT" if str(record_kind).upper() != "RAG_DOC" else "RAG_DOC"
        )
        records: List[ProductRecord] = []
        row_counter = 0

        for row_vals in rows_iter:
            if not row_vals or all(v is None or str(v).strip() == "" for v in row_vals):
                continue

            sku = _clean_cell_str(get_col(row_vals, "SKU Number", "SKU", "sku"))
            title_val = _clean_cell_str(get_col(row_vals, "Title", "title"))
            name_val = _clean_cell_str(
                get_col(row_vals, "Product Name", "Name", "name"),
                default=title_val or sku,
            )
            if not sku and not name_val:
                continue

            model_number = _clean_cell_str(
                get_col(row_vals, "Model Number", "Model", "model_number"),
                default=sku or name_val,
            )
            brand = _clean_cell_str(get_col(row_vals, "Brand", "brand"), default="NHP")
            supplier = _clean_cell_str(
                get_col(row_vals, "Supplier", "supplier"),
                default=brand or "NHP",
            )
            category = _clean_cell_str(
                get_col(row_vals, "Category", "category"),
                default="general",
            )
            status_val = _clean_cell_str(get_col(row_vals, "Status", "status"))
            colour_val = _clean_cell_str(get_col(row_vals, "Colour", "Color", "colour"))
            carton_qty = _clean_cell_str(get_col(row_vals, "Carton Qty", "carton_qty"))
            barcode_val = _clean_cell_str(get_col(row_vals, "APN/Barcode", "Barcode", "barcode"))
            description = _clean_cell_str(
                get_col(row_vals, "Description", "description"),
                default=title_val,
            )
            notes = _clean_cell_str(
                get_col(row_vals, "Notes", "Note", "notes"),
            )

            price_tiers = PriceTierSpec(
                new_price=_clean_cell_float(get_col(row_vals, "New Price", "new_price")),
                t3_price=_clean_cell_float(get_col(row_vals, "T3", "T3 Price", "t3_price")),
                t2_price=_clean_cell_float(get_col(row_vals, "T2", "T2 Price", "t2_price")),
                list_price=_clean_cell_float(get_col(row_vals, "List Price", "list_price")),
            ).with_computed_summary()

            extra_bits = [
                f"Status: {status_val}" if status_val else "",
                f"Colour: {colour_val}" if colour_val else "",
                f"Carton Qty: {carton_qty}" if carton_qty else "",
                f"Barcode: {barcode_val}" if barcode_val else "",
                notes,
            ]
            combined_notes = " | ".join(b for b in extra_bits if b)
            datasheet_text = "\n".join(
                p for p in [name_val, description, combined_notes] if p
            )
            specs = _extract_specs_from_text(datasheet_text)

            effective_sku = sku or model_number
            record_key = build_record_key(
                sku=effective_sku,
                brand=brand,
                supplier=supplier,
                variant_index=row_counter,
            )

            records.append(
                ProductRecord(
                    record_kind=resolved_kind,
                    record_key=record_key,
                    variant_index=row_counter,
                    sku=effective_sku,
                    model_number=model_number,
                    name=name_val,
                    brand=brand,
                    supplier=supplier,
                    category=category,
                    description=description,
                    datasheet_text=datasheet_text,
                    specs=specs,
                    new_price=price_tiers.new_price,
                    t3_price=price_tiers.t3_price,
                    t2_price=price_tiers.t2_price,
                    list_price=price_tiers.list_price,
                    price_tiers=price_tiers,
                )
            )
            row_counter += 1

        return records
    finally:
        wb.close()
