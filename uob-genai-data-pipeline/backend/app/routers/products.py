import io
import json
import math
import os
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.models.product import (
    NHP_PRODUCT_KIND,
    ProductRecord,
    RecordKind,
    slugify_sku,
)
from app.repositories.state_store import get_job, upsert_job
from app.services.catalog_ingestion import build_product_chunks
from app.services.nhp_xlsx_parser import parse_xlsx_path_records, resolve_record_kind
from app.services.product_search import ProductSearchService, SearchSortBy

router = APIRouter(prefix="/api/products", tags=["products"])

_search_service: Optional[ProductSearchService] = None
_product_repo = None

UPLOAD_CHUNK_BYTES = 1024 * 1024  # 1 MB stream chunk
UPLOAD_TEMP_DIR = Path(os.getenv("NHP_UPLOAD_TEMP_DIR", "/app/data/nhp_ingest_uploads"))


def configure_product_router(repo, search_service: ProductSearchService) -> None:
    global _product_repo, _search_service
    _product_repo = repo
    _search_service = search_service


def _get_product_repo():
    return _product_repo


def _set_job_state(job_id: str, **updates: Any) -> None:
    resolved_job_id = str(updates.get("job_id") or job_id)
    existing = get_job(resolved_job_id) or {"job_id": resolved_job_id}
    clean_updates = {k: v for k, v in updates.items() if k != "job_id"}
    merged = {**existing, **clean_updates, "job_id": resolved_job_id}
    upsert_job(resolved_job_id, merged)


def _get_job_state(job_id: str) -> Optional[Dict[str, Any]]:
    job = get_job(job_id)
    return dict(job) if job is not None else None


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


def _to_valid_price(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        num = float(val)
        return None if (math.isnan(num) or math.isinf(num) or num < 0.0) else round(num, 2)
    text = str(val).strip().replace("$", "").replace(",", "")
    if not text:
        return None
    try:
        num = float(text)
        return None if (math.isnan(num) or math.isinf(num) or num < 0.0) else round(num, 2)
    except ValueError:
        return None


def _extract_price_from_text(text: str, patterns: List[str]) -> Optional[float]:
    if not text:
        return None
    for pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            val = _to_valid_price(m.group(1))
            if val is not None:
                return val
    return None


def _build_price_tier_fields(meta: Dict[str, Any], full_text: str) -> Dict[str, str]:
    new_price = _to_valid_price(meta.get("new_price"))
    if new_price is None:
        new_price = _extract_price_from_text(
            full_text,
            [r"\bnew[_\s-]*price\s*[:=]?\s*\$?\s*([0-9]+(?:\.[0-9]+)?)"],
        )

    t3_price = _to_valid_price(meta.get("t3_price"))
    if t3_price is None:
        t3_price = _extract_price_from_text(
            full_text,
            [r"\bt3[_\s-]*price\s*[:=]?\s*\$?\s*([0-9]+(?:\.[0-9]+)?)", r"\bT3\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)"],
        )

    t2_price = _to_valid_price(meta.get("t2_price"))
    if t2_price is None:
        t2_price = _extract_price_from_text(
            full_text,
            [r"\bt2[_\s-]*price\s*[:=]?\s*\$?\s*([0-9]+(?:\.[0-9]+)?)", r"\bT2\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)"],
        )

    list_price = _to_valid_price(meta.get("list_price"))
    if list_price is None:
        list_price = _extract_price_from_text(
            full_text,
            [r"\blist[_\s-]*price\s*[:=]?\s*\$?\s*([0-9]+(?:\.[0-9]+)?)"],
        )

    tier_pairs = [
        ("New Price", new_price),
        ("T3", t3_price),
        ("T2", t2_price),
        ("List Price", list_price),
    ]
    valid = [(label, val) for label, val in tier_pairs if val is not None]

    lowest_price = _to_valid_price(meta.get("lowest_price"))
    highest_price = _to_valid_price(meta.get("highest_price"))
    lowest_tier = str(meta.get("lowest_tier") or "").strip() or None
    highest_tier = str(meta.get("highest_tier") or "").strip() or None
    tier_spread = _to_valid_price(meta.get("tier_spread"))

    if valid:
        low_k, low_v = min(valid, key=lambda x: x[1])
        high_k, high_v = max(valid, key=lambda x: x[1])
        if lowest_price is None:
            lowest_price = low_v
        if lowest_tier is None:
            lowest_tier = low_k
        if highest_price is None:
            highest_price = high_v
        if highest_tier is None:
            highest_tier = high_k
        if tier_spread is None:
            tier_spread = round(high_v - low_v, 2)

    def fmt_price(v: Optional[float]) -> str:
        return f"{v:,.2f}" if v is not None else "-"

    return {
        "new_price": fmt_price(new_price),
        "t3_price": fmt_price(t3_price),
        "t2_price": fmt_price(t2_price),
        "list_price": fmt_price(list_price),
        "lowest_price": fmt_price(lowest_price),
        "highest_price": fmt_price(highest_price),
        "lowest_tier": lowest_tier or "-",
        "highest_tier": highest_tier or "-",
        "tier_spread": fmt_price(tier_spread),
    }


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

    price_fields = _build_price_tier_fields(merged_meta, full_text)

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
        ("New Price", price_fields["new_price"]),
        ("T3 Price", price_fields["t3_price"]),
        ("T2 Price", price_fields["t2_price"]),
        ("List Price", price_fields["list_price"]),
        ("Lowest Price", price_fields["lowest_price"]),
        ("Highest Price", price_fields["highest_price"]),
        ("Lowest Tier", price_fields["lowest_tier"]),
        ("Highest Tier", price_fields["highest_tier"]),
        ("Tier Spread", price_fields["tier_spread"]),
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
    top_k: int = Field(default=5, ge=1, le=100)
    top_n: Optional[int] = Field(default=None, ge=1, le=100)
    sort_by: SearchSortBy = Field(default="match")
    context_skus: Optional[List[str]] = Field(default=None)

    @model_validator(mode="after")
    def _apply_top_n_alias(self) -> "SearchRequest":
        if self.top_n is not None:
            self.top_k = self.top_n
        return self


class CompareRequest(BaseModel):
    sku_a: str = Field(..., min_length=1)
    sku_b: str = Field(..., min_length=1)


class IngestRequest(BaseModel):
    products: Optional[List[ProductRecord]] = None
    sample_file_path: str = "data/sample_nhp_products.json"
    async_mode: bool = Field(default=True)


def _load_raw_records_from_request(req: IngestRequest) -> List[dict]:
    if req.products is not None:
        return [rec.model_dump() for rec in req.products]

    path = Path(req.sample_file_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Sample file not found: {req.sample_file_path}")
    raw_items = json.loads(path.read_text(encoding="utf-8"))
    return [ProductRecord(**item).model_dump() for item in raw_items]


def _run_sync_records_ingestion(raw_records: List[dict]) -> Dict[str, Any]:
    if _product_repo is None:
        raise RuntimeError("Product repository not initialized")

    records = [ProductRecord(**item) for item in raw_records]
    total_chunks = 0
    resolved_record_kind: RecordKind = NHP_PRODUCT_KIND

    for rec in records:
        chunks = build_product_chunks(rec)
        if chunks:
            resolved_record_kind = resolve_record_kind(chunks, fallback=rec.record_kind)
            total_chunks += _product_repo.upsert_product_chunks(rec.sku, chunks)

    return {
        "status": "COMPLETED",
        "stage": "3/3 Completed",
        "progress_percent": 100,
        "records_total": len(records),
        "records_processed": len(records),
        "chunks_indexed": total_chunks,
        "collection": _product_repo.collection.name,
        "record_kind": resolved_record_kind,
        "error_message": None,
    }


@router.post("/ingest")
def ingest_products(req: IngestRequest):
    if _product_repo is None:
        raise HTTPException(status_code=503, detail="Product repository not initialized")

    raw_records = _load_raw_records_from_request(req)

    if req.async_mode:
        from app.workers.tasks import ingest_nhp_records_task

        job_id = f"nhp-ingest-{uuid.uuid4().hex[:10]}"
        initial_state = {
            "job_id": job_id,
            "celery_task_id": None,
            "status": "QUEUED",
            "stage": "Queued for Celery worker ingestion",
            "progress_percent": 5,
            "records_total": len(raw_records),
            "records_processed": 0,
            "chunks_indexed": 0,
            "collection": _product_repo.collection.name,
            "record_kind": NHP_PRODUCT_KIND,
            "error_message": None,
        }
        _set_job_state(job_id, **{k: v for k, v in initial_state.items() if k != "job_id"})
        async_res = ingest_nhp_records_task.delay(job_id, raw_records)
        _set_job_state(job_id, celery_task_id=async_res.id)
        return {
            "accepted": True,
            "async_mode": True,
            **initial_state,
            "celery_task_id": async_res.id,
        }

    result = _run_sync_records_ingestion(raw_records)
    return {
        "accepted": True,
        "async_mode": False,
        **result,
    }


@router.post("/ingest/upload")
async def ingest_products_upload(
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

    UPLOAD_TEMP_DIR.mkdir(parents=True, exist_ok=True)
    job_id = f"nhp-ingest-{uuid.uuid4().hex[:10]}"
    temp_path = UPLOAD_TEMP_DIR / f"{job_id}.xlsx"

    bytes_written = 0
    try:
        with temp_path.open("wb") as out_file:
            while True:
                chunk = await file.read(UPLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                out_file.write(chunk)
                bytes_written += len(chunk)
    except Exception as exc:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
        raise HTTPException(status_code=500, detail=f"Failed to save uploaded file: {exc}") from exc
    finally:
        await file.close()

    if bytes_written == 0:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
        raise HTTPException(status_code=400, detail="Uploaded .xlsx file is empty")

    resolved_kind: RecordKind = (
        "NHP_PRODUCT" if str(record_kind).upper() != "RAG_DOC" else "RAG_DOC"
    )
    resolved_sheet = (sheet_name or "").strip() or "NHP Price List"

    if async_mode:
        from app.workers.tasks import ingest_nhp_xlsx_task

        initial_state = {
            "job_id": job_id,
            "celery_task_id": None,
            "status": "QUEUED",
            "stage": f"Uploaded {filename} ({bytes_written:,} bytes); dispatched to Celery worker",
            "progress_percent": 3,
            "records_total": 0,
            "records_processed": 0,
            "chunks_indexed": 0,
            "collection": _product_repo.collection.name,
            "record_kind": resolved_kind,
            "error_message": None,
        }
        _set_job_state(job_id, **{k: v for k, v in initial_state.items() if k != "job_id"})
        async_res = ingest_nhp_xlsx_task.delay(
            job_id,
            str(temp_path),
            resolved_sheet,
            resolved_kind,
        )
        _set_job_state(job_id, celery_task_id=async_res.id)
        return {
            "accepted": True,
            "async_mode": True,
            **initial_state,
            "celery_task_id": async_res.id,
        }

    try:
        records = parse_xlsx_path_records(
            file_path=temp_path,
            sheet_name=resolved_sheet,
            record_kind=resolved_kind,
        )
        if not records:
            raise HTTPException(
                status_code=400,
                detail=f"No valid product rows found in sheet '{resolved_sheet}'",
            )
        result = _run_sync_records_ingestion([rec.model_dump() for rec in records])
        return {
            "accepted": True,
            "async_mode": False,
            **result,
        }
    finally:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass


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

    cleaned_context: List[str] = []
    for raw_sku in req.context_skus or []:
        if isinstance(raw_sku, str):
            sku = raw_sku.strip().upper()
            if sku and sku not in cleaned_context:
                cleaned_context.append(sku)

    context_arg = cleaned_context or None

    try:
        return _search_service.search_products(
            query=req.query,
            top_k=req.top_k,
            sort_by=req.sort_by,
            context_skus=context_arg,
        )
    except TypeError:
        return _search_service.search_products(
            query=req.query,
            top_k=req.top_k,
            sort_by=req.sort_by,
        )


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
