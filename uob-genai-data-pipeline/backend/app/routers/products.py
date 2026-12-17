import io
import json
import math
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from openpyxl import load_workbook
from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.models.product import (
    NHP_PRODUCT_KIND,
    PriceTierSpec,
    ProductChunk,
    ProductRecord,
    RecordKind,
    TechnicalSpec,
    build_record_key,
    slugify_sku,
)
from app.services.catalog_ingestion import build_product_chunks
from app.services.product_search import ProductSearchService

router = APIRouter(prefix="/api/products", tags=["products"])

# Initialized at app startup/wiring so repository & search service are reused across requests
_search_service: Optional[ProductSearchService] = None
_product_repo = None

# In-memory job tracker for asynchronous product ingestion
_INGEST_JOBS: Dict[str, Dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()


def configure_product_router(repo, search_service: ProductSearchService) -> None:
    global _product_repo, _search_service
    _product_repo = repo
    _search_service = search_service


def _set_job_state(job_id: str, **updates: Any) -> None:
    filtered_updates = {k: v for k, v in updates.items() if k != "job_id"}
    with _JOBS_LOCK:
        current = _INGEST_JOBS.get(job_id, {"job_id": job_id})
        current.update(filtered_updates)
        current["job_id"] = job_id
        _INGEST_JOBS[job_id] = current


def _get_job_state(job_id: str) -> Optional[Dict[str, Any]]:
    with _JOBS_LOCK:
        job = _INGEST_JOBS.get(job_id)
        return dict(job) if job is not None else None


def _resolve_record_kind(chunks: List[ProductChunk], fallback: RecordKind) -> RecordKind:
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


def _extract_chunk_text(chunk: Any) -> str:
    if isinstance(chunk, dict):
        return str(chunk.get("text") or chunk.get("document") or "")
    return str(getattr(chunk, "text", None) or getattr(chunk, "document", None) or chunk)


def _extract_chunk_metadata(chunk: Any) -> Dict[str, Any]:
    if isinstance(chunk, dict):
        meta = chunk.get("metadata")
        return dict(meta) if isinstance(meta, dict) else {}
    meta = getattr(chunk, "metadata", None)
    return dict(meta) if isinstance(meta, dict) else {}


def _fetch_chunks_for_sku(repo: Any, sku: str) -> List[Any]:
    for method_name in ("get_chunks_by_sku", "get_by_sku", "list_chunks_by_sku"):
        fn = getattr(repo, method_name, None)
        if callable(fn):
            res = fn(sku)
            if res:
                return list(res)

    collection = getattr(repo, "collection", None)
    if collection is not None and hasattr(collection, "get"):
        got = collection.get(
            where={
                "$and": [
                    {"sku": sku},
                    {"record_kind": NHP_PRODUCT_KIND},
                ]
            }
        )
        docs = (got or {}).get("documents") or []
        metas = (got or {}).get("metadatas") or []
        return [
            {"text": doc, "metadata": metas[i] if i < len(metas) else {}}
            for i, doc in enumerate(docs)
        ]

    return []


def _format_price_tiers_summary(meta: Dict[str, Any]) -> str:
    tiers = [
        ("New Price", meta.get("new_price")),
        ("T3", meta.get("t3_price")),
        ("T2", meta.get("t2_price")),
        ("List Price", meta.get("list_price")),
    ]
    present = [
        (k, float(v))
        for k, v in tiers
        if v is not None and not (isinstance(v, float) and math.isnan(v)) and float(v) >= 0.0
    ]
    if not present:
        return "-"

    parts = [f"{k}: {v:,.2f}" for k, v in present]
    low_k, low_v = min(present, key=lambda x: x[1])
    high_k, high_v = max(present, key=lambda x: x[1])
    spread = high_v - low_v
    return (
        " | ".join(parts)
        + f" (Lowest: {low_k} {low_v:,.2f}, Highest: {high_k} {high_v:,.2f}, Spread: {spread:,.2f})"
    )


def _build_spec_rows(sku: str, chunks: List[Any]) -> List[Tuple[str, str]]:
    merged_meta: Dict[str, Any] = {}
    combined_texts: List[str] = []

    for ch in chunks:
        merged_meta.update(_extract_chunk_metadata(ch))
        txt = _extract_chunk_text(ch).strip()
        if txt:
            combined_texts.append(txt)

    full_text = " ".join(combined_texts)

    def pick_or_regex(keys: List[str], patterns: List[str]) -> Optional[str]:
        for k in keys:
            val = merged_meta.get(k)
            if val is not None and str(val).strip() != "":
                return str(val).strip()
        for pat in patterns:
            m = re.search(pat, full_text, flags=re.IGNORECASE)
            if m:
                return m.group(1).strip()
        return None

    model_number = pick_or_regex(
        ["model_number", "model"],
        [r"\bmodel(?:\s+number)?\s*[:\-]?\s*([A-Z0-9\-]+)"],
    )
    category = pick_or_regex(
        ["category"],
        [r"\bcategory\s*[:\-]?\s*([A-Za-z ]+?)(?:,|\.|\n|$)"],
    )
    voltage = pick_or_regex(
        ["voltage", "voltage_raw", "rated_voltage"],
        [r"(?:voltage|rated operational voltage)\s*(?:of\s*)?([0-9]+(?:\.[0-9]+)?\s*(?:VDC|VAC|V))"],
    )
    current_val = pick_or_regex(
        ["current_a", "rated_current"],
        [r"(?:current|rated current)\s*(?:of\s*)?([0-9]+(?:\.[0-9]+)?)\s*A\b"],
    )
    phases = pick_or_regex(
        ["phases"],
        [r"\b([13])\s*-\s*phase\b", r"\b([13])\s*phase\b"],
    )
    breaking_ka = pick_or_regex(
        ["breaking_ka", "breaking_capacity"],
        [r"breaking capacity\s*(?:of\s*)?([0-9]+(?:\.[0-9]+)?)\s*kA\b"],
    )
    ip_rating = pick_or_regex(
        ["ip_rating", "ip"],
        [r"\b(IP[0-9]{2}[A-Z]?)\b"],
    )
    mounting = pick_or_regex(
        ["mounting"],
        [r"\b(DIN[\s_-]?rail|Panel[\s_-]?mount|Surface[\s_-]?mount)\b"],
    )
    brand = pick_or_regex(["brand"], []) or "NHP"
    supplier = pick_or_regex(["supplier"], []) or brand

    current_display = (
        f"{current_val} A"
        if current_val and not str(current_val).upper().endswith("A")
        else (current_val or "-")
    )
    phases_display = f"{phases}-Phase" if phases and str(phases) != "-1" else "- (control duty)"
    breaking_display = (
        f"{breaking_ka} kA"
        if breaking_ka and str(breaking_ka) != "-1.0" and not str(breaking_ka).lower().endswith("ka")
        else (breaking_ka if breaking_ka and str(breaking_ka) != "-1.0" else "-")
    )

    rows: List[Tuple[str, str]] = [
        ("SKU", sku),
        ("Model Number", model_number or "-"),
        ("Brand", brand),
        ("Supplier", supplier),
        ("Category", category or "-"),
        ("Rated Voltage", voltage or "-"),
        ("Rated Current", current_display),
        ("Phases", phases_display),
        ("Breaking Capacity", breaking_display),
        ("IP Rating", ip_rating or "-"),
        ("Mounting", mounting or "-"),
        ("Price Tiers", _format_price_tiers_summary(merged_meta)),
        ("Datasheet Endpoint", f"/api/products/{sku}/datasheet.pdf"),
    ]

    if combined_texts:
        summary_text = "\n".join(dict.fromkeys(combined_texts))
        rows.append(("Specification Notes", summary_text))

    return rows


def _render_datasheet_pdf_table(sku: str, rows: List[Tuple[str, str]]) -> bytes:
    buf = io.BytesIO()
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "SpecTitle",
        parent=styles["Heading1"],
        fontSize=14,
        leading=18,
        textColor=colors.HexColor("#111827"),
        spaceAfter=4,
    )
    subtitle_style = ParagraphStyle(
        "SpecSubtitle",
        parent=styles["Normal"],
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#4B5563"),
    )
    header_style = ParagraphStyle(
        "SpecHeader",
        parent=styles["BodyText"],
        fontSize=9.5,
        leading=12,
        textColor=colors.white,
    )
    attr_style = ParagraphStyle(
        "SpecAttr",
        parent=styles["BodyText"],
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#111827"),
    )
    val_style = ParagraphStyle(
        "SpecVal",
        parent=styles["BodyText"],
        fontSize=9,
        leading=12.5,
        textColor=colors.HexColor("#1F2937"),
    )

    table_rows = [
        [
            Paragraph("<b>Attribute</b>", header_style),
            Paragraph("<b>Specification / Value</b>", header_style),
        ]
    ]

    for attr, val in rows:
        safe_val = (
            str(val)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\n", "<br/>")
        )
        safe_attr = (
            str(attr)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        table_rows.append([
            Paragraph(f"<b>{safe_attr}</b>", attr_style),
            Paragraph(safe_val, val_style),
        ])

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36,
        title=f"Product Technical Specification Sheet - {sku}",
    )

    table = Table(
        table_rows,
        colWidths=[150, 373],
        repeatRows=1,
        splitByRow=1,
    )
    table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#111827")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F9FAFB")]),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#D1D5DB")),
            ("LINEBELOW", (0, 0), (-1, 0), 1.0, colors.HexColor("#111827")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ])
    )

    story = [
        Paragraph(f"Product Technical Specification Sheet - {sku}", title_style),
        Paragraph("Structured Technical Datasheet", subtitle_style),
        Spacer(1, 12),
        table,
    ]

    doc.build(story)
    buf.seek(0)
    return buf.getvalue()


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    top_k: int = Field(default=5, ge=1, le=20)


class CompareRequest(BaseModel):
    sku_a: str = Field(..., min_length=1)
    sku_b: str = Field(..., min_length=1)


class IngestRequest(BaseModel):
    products: Optional[List[ProductRecord]] = None
    sample_file_path: str = "data/sample_nhp_products.json"
    async_mode: bool = Field(default=True)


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


def _parse_xlsx_records(
    file_bytes: bytes,
    sheet_name: str,
    record_kind: str = NHP_PRODUCT_KIND,
) -> List[ProductRecord]:
    try:
        wb = load_workbook(filename=io.BytesIO(file_bytes), read_only=True, data_only=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid .xlsx workbook: {exc}") from exc

    try:
        if not wb.sheetnames:
            raise HTTPException(status_code=400, detail="Excel workbook contains no sheets")

        requested_sheet = (sheet_name or "").strip()
        target_sheet = requested_sheet if requested_sheet else wb.sheetnames[0]
        if target_sheet not in wb.sheetnames:
            raise HTTPException(
                status_code=400,
                detail=f"Sheet '{target_sheet}' not found. Available sheets: {wb.sheetnames}",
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
                    specs=TechnicalSpec(),
                    price_tiers=price_tiers,
                )
            )
            row_counter += 1

        return records
    finally:
        wb.close()


def _load_records_from_request(req: IngestRequest) -> List[ProductRecord]:
    if req.products is not None:
        return req.products

    path = Path(req.sample_file_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Sample file not found: {req.sample_file_path}")
    raw_items = json.loads(path.read_text(encoding="utf-8"))
    return [ProductRecord(**item) for item in raw_items]


def _run_product_ingest_batch(job_id: Optional[str], records: List[ProductRecord]) -> Dict[str, Any]:
    if _product_repo is None:
        raise RuntimeError("Product repository not initialized")

    total_records = len(records)
    if job_id:
        _set_job_state(
            job_id,
            status="RUNNING",
            stage="1/2 Building chunks & normalizing specs",
            progress_percent=10 if total_records > 0 else 100,
            records_total=total_records,
            records_processed=0,
            chunks_indexed=0,
        )

    total_chunks = 0
    processed = 0
    resolved_record_kind: RecordKind = NHP_PRODUCT_KIND

    for rec in records:
        chunks = build_product_chunks(rec)
        if chunks:
            resolved_record_kind = _resolve_record_kind(chunks, fallback=rec.record_kind)
            total_chunks += _product_repo.upsert_product_chunks(rec.sku, chunks)
        processed += 1

        if job_id:
            pct = 15 + int((processed / max(total_records, 1)) * 80)
            _set_job_state(
                job_id,
                stage=f"2/2 Upserting products ({processed}/{total_records})",
                progress_percent=min(pct, 95),
                records_processed=processed,
                chunks_indexed=total_chunks,
                record_kind=resolved_record_kind,
            )

    result = {
        "status": "COMPLETED",
        "stage": "Completed",
        "progress_percent": 100,
        "records_total": total_records,
        "records_processed": total_records,
        "chunks_indexed": total_chunks,
        "collection": _product_repo.collection.name,
        "record_kind": resolved_record_kind,
    }
    if job_id:
        _set_job_state(job_id, **result)
    return result


def _background_ingest_worker(job_id: str, records: List[ProductRecord]) -> None:
    try:
        _run_product_ingest_batch(job_id=job_id, records=records)
    except Exception as exc:
        _set_job_state(
            job_id,
            status="FAILED",
            stage="Failed",
            error_message=str(exc),
        )


@router.post("/ingest")
def ingest_products(req: IngestRequest, background_tasks: BackgroundTasks):
    if _product_repo is None:
        raise HTTPException(status_code=503, detail="Product repository not initialized")

    records = _load_records_from_request(req)

    if req.async_mode:
        job_id = f"nhp-ingest-{uuid.uuid4().hex[:10]}"
        initial_state = {
            "job_id": job_id,
            "status": "QUEUED",
            "stage": "Queued for background ingestion",
            "progress_percent": 5,
            "records_total": len(records),
            "records_processed": 0,
            "chunks_indexed": 0,
            "collection": _product_repo.collection.name,
            "record_kind": NHP_PRODUCT_KIND,
            "error_message": None,
        }
        _set_job_state(job_id, **{k: v for k, v in initial_state.items() if k != "job_id"})
        background_tasks.add_task(_background_ingest_worker, job_id, records)
        return {
            "accepted": True,
            "async_mode": True,
            **initial_state,
        }

    result = _run_product_ingest_batch(job_id=None, records=records)
    return {
        "accepted": True,
        "async_mode": False,
        **result,
    }


@router.post("/ingest/upload")
async def ingest_products_upload(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    record_kind: str = Form(NHP_PRODUCT_KIND),
    sheet_name: str = Form("NHP Price List"),
    async_mode: bool = Form(True),
):
    if _product_repo is None:
        raise HTTPException(status_code=503, detail="Product repository not initialized")

    filename = (file.filename or "").strip()
    if not filename.lower().endswith(".xlsx"):
        raise HTTPException(
            status_code=400,
            detail="Only .xlsx files are supported on /api/products/ingest/upload",
        )

    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded .xlsx file is empty")

    records = _parse_xlsx_records(
        file_bytes=file_bytes,
        sheet_name=sheet_name,
        record_kind=record_kind,
    )
    if not records:
        raise HTTPException(
            status_code=400,
            detail=f"No valid product rows found in sheet '{sheet_name}'",
        )

    resolved_kind: RecordKind = (
        "NHP_PRODUCT" if str(record_kind).upper() != "RAG_DOC" else "RAG_DOC"
    )

    if async_mode:
        job_id = f"nhp-ingest-{uuid.uuid4().hex[:10]}"
        initial_state = {
            "job_id": job_id,
            "status": "QUEUED",
            "stage": f"Queued {filename} ({sheet_name})",
            "progress_percent": 5,
            "records_total": len(records),
            "records_processed": 0,
            "chunks_indexed": 0,
            "collection": _product_repo.collection.name,
            "record_kind": resolved_kind,
            "error_message": None,
        }
        _set_job_state(job_id, **{k: v for k, v in initial_state.items() if k != "job_id"})
        background_tasks.add_task(_background_ingest_worker, job_id, records)
        return {
            "accepted": True,
            "async_mode": True,
            **initial_state,
        }

    result = _run_product_ingest_batch(job_id=None, records=records)
    return {
        "accepted": True,
        "async_mode": False,
        **result,
    }


@router.get("/ingest/jobs/{job_id}")
def get_product_ingest_job(job_id: str):
    job = _get_job_state(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Ingest job not found: {job_id}")
    return job


@router.post("/search")
def search_products(req: SearchRequest):
    if _search_service is None:
        raise HTTPException(status_code=503, detail="Product search service not initialized")
    return _search_service.search_products(query=req.query, top_k=req.top_k)


@router.post("/compare")
def compare_products(req: CompareRequest):
    if _search_service is None:
        raise HTTPException(status_code=503, detail="Product search service not initialized")
    return _search_service.compare_models(sku_a=req.sku_a, sku_b=req.sku_b)


@router.get("/{sku}/datasheet.pdf")
def get_product_datasheet_pdf(sku: str):
    if _product_repo is None:
        raise HTTPException(status_code=503, detail="Product repository not initialized")

    chunks = _fetch_chunks_for_sku(_product_repo, sku)
    if not chunks:
        raise HTTPException(status_code=404, detail=f"Product SKU not found: {sku}")

    rows = _build_spec_rows(sku, chunks)
    pdf_bytes = _render_datasheet_pdf_table(sku, rows)
    safe_name = slugify_sku(sku)

    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{safe_name}-datasheet.pdf"'},
    )
