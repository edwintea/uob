import React, { useEffect, useRef, useState } from "react";
import { DomainTag, IngestPayload, SourceType } from "../types";

type IngestionMode = "RAG_DOC" | "NHP_PRODUCT";
type JobStatusPhase = "IDLE" | "QUEUED" | "RUNNING" | "COMPLETED" | "FAILED";
type LoadTargetExt = ".txt" | ".md" | ".json" | ".xlsx";

export interface NhpIngestSummary {
    job_id?: string;
    status?: string;
    products_processed: number;
    chunks_indexed: number;
    record_kind?: string;
    elapsed_ms?: number;
}

interface Props {
    onSubmitted: (jobIdOrInfo: string) => void;
    onNhpIngested?: (info: NhpIngestSummary) => void;
}

const SAMPLE_DOC = `Enterprise Operations & Incident Escalation Runbook
1. Purpose: Standardize data ingestion, validation, and exception handling across upstream operational feeds and downstream GenAI knowledge retrieval workflows.
2. Data Contract & Reconciliation: Every batch or API payload must include source_system, domain tag, timestamp, and expected record count. Any mismatch above 5% flags a reconciliation warning for operational review.
3. Incident Triage: When an upstream feed delays or fails schema validation, isolate the affected batch, preserve raw payload metadata for root cause analysis, notify application and data platform owners, and avoid partial silent writes into downstream search/RAG indexes.
4. RAG Readiness: Normalize whitespace, enrich chunks with source provenance and domain metadata, and verify chunk boundaries before indexing.`;

const SAMPLE_NHP_JSON = JSON.stringify(
    [
        {
            sku: "NHP-CONT-43A-3P-IP56-041",
            model_number: "CA7-43A-450V-IP56",
            name: "NHP Contactor 43A 450V 3-Phase IP56 Panel mount",
            brand: "NHP",
            supplier: "NHP",
            category: "Contactor",
            description:
                "NHP contactor rated at 450V and 43A, 3-phase, IP56 protection, Panel mount mounting.",
            datasheet_url: "/api/products/NHP-CONT-43A-3P-IP56-041/datasheet.pdf",
            datasheet_text:
                "Rated operational voltage 450V, rated current 43A, 3-phase, IP56 protection, Panel mount mountable.",
            specs: {
                voltage_raw: "450V",
                voltage_norm: "450V",
                current_a: 43.0,
                phases: 3,
                breaking_ka: null,
                ip_rating: "IP56",
                mounting: "PANEL_MOUNT",
            },
        },
        {
            sku: "NHP-RLY-5A-IP20-069",
            model_number: "MY4N-5A-24VDC-IP20",
            name: "NHP Control Relay 5A 24VDC IP20 DIN rail",
            brand: "NHP",
            supplier: "NHP",
            category: "Relay",
            description:
                "NHP control relay rated at 24VDC and 5A, control duty, IP20 protection, DIN rail mounting.",
            datasheet_url: "/api/products/NHP-RLY-5A-IP20-069/datasheet.pdf",
            datasheet_text:
                "Rated operational voltage 24VDC, rated current 5A, IP20 protection, DIN rail mountable.",
            specs: {
                voltage_raw: "24VDC",
                voltage_norm: "24VDC",
                current_a: 5.0,
                phases: null,
                breaking_ka: null,
                ip_rating: "IP20",
                mounting: "DIN_RAIL",
            },
        },
    ],
    null,
    2
);

function getFileExt(fileName: string): string {
    const idx = fileName.toLowerCase().lastIndexOf(".");
    return idx >= 0 ? fileName.toLowerCase().slice(idx) : "";
}

async function readErrorMessage(res: Response, fallback: string): Promise<string> {
    const raw = await res.text();
    if (!raw) return `${fallback} (HTTP ${res.status})`;
    try {
        const parsed = JSON.parse(raw);
        if (typeof parsed?.detail === "string") return parsed.detail;
        if (typeof parsed?.message === "string") return parsed.message;
    } catch {
        // Non-JSON body such as HTML 502/504 from reverse proxy
    }
    return raw.slice(0, 200);
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export const IngestionForm: React.FC<Props> = ({ onSubmitted, onNhpIngested }) => {
    const [mode, setMode] = useState<IngestionMode>("RAG_DOC");

    // Existing RAG ingestion state
    const [sourceSystem, setSourceSystem] = useState("GTO_KNOWLEDGE_HUB");
    const [targetSystem, setTargetSystem] = useState("GENAI_RAG_INDEX");
    const [sourceType, setSourceType] = useState<SourceType>("POLICY_DOC");
    const [domain, setDomain] = useState<DomainTag>("INCIDENT_RUNBOOK");
    const [documentTitle, setDocumentTitle] = useState(
        "Data Integration & Incident Triage SOP v1.2"
    );
    const [rawContent, setRawContent] = useState(SAMPLE_DOC);
    const [recordsExpected, setRecordsExpected] = useState(3);
    const [chunkSize, setChunkSize] = useState(200);
    const [overlap, setOverlap] = useState(10);

    // NHP Product ingestion state (record_kind: "NHP_PRODUCT")
    const [nhpJsonText, setNhpJsonText] = useState(SAMPLE_NHP_JSON);
    const [sampleFilePath, setSampleFilePath] = useState("data/sample_nhp_products.json");
    const [xlsxSheetName, setXlsxSheetName] = useState("NHP Price List");
    const [uploadedXlsxFile, setUploadedXlsxFile] = useState<File | null>(null);
    const [loadedFileName, setLoadedFileName] = useState<string | null>(null);
    const [nhpPhase, setNhpPhase] = useState<JobStatusPhase>("IDLE");
    const [nhpPercent, setNhpPercent] = useState(0);
    const [nhpStageLabel, setNhpStageLabel] = useState("Ready to ingest NHP catalogue");
    const [nhpSummary, setNhpSummary] = useState<NhpIngestSummary | null>(null);

    const [submitting, setSubmitting] = useState(false);
    const [feedback, setFeedback] = useState<string | null>(null);
    const [isError, setIsError] = useState(false);

    const fileInputRef = useRef<HTMLInputElement | null>(null);
    const pendingExtRef = useRef<LoadTargetExt | null>(null);
    const mountedRef = useRef(true);
    const runSeqRef = useRef(0);

    useEffect(() => {
        mountedRef.current = true;
        return () => {
            mountedRef.current = false;
            runSeqRef.current += 1;
        };
    }, []);

    const triggerFilePicker = (ext: LoadTargetExt) => {
        setIsError(false);
        setFeedback(null);
        pendingExtRef.current = ext;

        if (ext === ".xlsx" && mode !== "NHP_PRODUCT") {
            setMode("NHP_PRODUCT");
        }

        if (fileInputRef.current) {
            fileInputRef.current.value = "";
            fileInputRef.current.accept =
                ext === ".xlsx"
                    ? ".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    : ext;
            fileInputRef.current.click();
        }
    };

    const pollNhpIngestJob = async (jobId: string, startedAt: number, runId: number) => {
        const maxPolls = 300; // up to ~5 minutes at 1s interval
        for (let attempt = 0; attempt < maxPolls; attempt++) {
            if (!mountedRef.current || runSeqRef.current !== runId) return;

            await sleep(1000);
            if (!mountedRef.current || runSeqRef.current !== runId) return;

            const pollRes = await fetch(`api/products/ingest/jobs/${encodeURIComponent(jobId)}`);
            if (!pollRes.ok) {
                throw new Error(await readErrorMessage(pollRes, "Failed to poll NHP ingest job"));
            }

            const jobData = await pollRes.json();
            const status = String(jobData.status || "RUNNING").toUpperCase();
            const pct =
                typeof jobData.progress_percent === "number"
                    ? jobData.progress_percent
                    : status === "COMPLETED"
                    ? 100
                    : status === "QUEUED"
                    ? 10
                    : 50;

            const processed = Number(jobData.records_processed ?? 0);
            const total = Number(jobData.records_total ?? 0);
            const chunks = Number(jobData.chunks_indexed ?? 0);
            const kind = String(jobData.record_kind || "NHP_PRODUCT");

            if (!mountedRef.current || runSeqRef.current !== runId) return;

            setNhpPercent(pct);
            setNhpStageLabel(
                jobData.stage
                    ? `${jobData.stage} (${processed}/${total || "?"})`
                    : `Status: ${status} (${processed}/${total || "?"})`
            );

            if (status === "COMPLETED") {
                const elapsedMs = Math.round(performance.now() - startedAt);
                const summary: NhpIngestSummary = {
                    job_id: jobId,
                    status,
                    products_processed: processed,
                    chunks_indexed: chunks,
                    record_kind: kind,
                    elapsed_ms: elapsedMs,
                };
                setNhpPhase("COMPLETED");
                setNhpPercent(100);
                setNhpStageLabel(`Completed in ${elapsedMs} ms (${jobId})`);
                setNhpSummary(summary);
                setIsError(false);
                setFeedback(
                    `Indexed ${processed} NHP products (${chunks} chunks, record_kind=${kind})`
                );
                onNhpIngested?.(summary);
                return;
            }

            if (status === "FAILED") {
                throw new Error(jobData.error_message || `NHP ingest job ${jobId} failed`);
            }

            setNhpPhase(status === "QUEUED" ? "QUEUED" : "RUNNING");
        }

        throw new Error(`Timed out waiting for NHP ingest job ${jobId} to finish`);
    };

    const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
        const file = e.target.files?.[0];
        const expectedExt = pendingExtRef.current;
        pendingExtRef.current = null;
        e.target.value = "";

        if (!file) return;

        const ext = getFileExt(file.name);
        const allowed: LoadTargetExt[] = [".txt", ".md", ".json", ".xlsx"];
        if (!allowed.includes(ext as LoadTargetExt)) {
            setIsError(true);
            setFeedback(`Unsupported file extension "${ext || "unknown"}". Use .txt, .md, .json, or .xlsx.`);
            return;
        }

        if (expectedExt && ext !== expectedExt) {
            setIsError(true);
            setFeedback(`Selected file (${ext}) does not match Load ${expectedExt}.`);
            return;
        }

        setIsError(false);

        if (ext === ".xlsx") {
            setMode("NHP_PRODUCT");
            setUploadedXlsxFile(file);
            setLoadedFileName(file.name);
            setNhpPhase("IDLE");
            setNhpPercent(0);
            setNhpStageLabel(
                `Loaded Excel file: ${file.name} (sheet: ${xlsxSheetName || "NHP Price List"})`
            );
            setFeedback(`Loaded Excel file: ${file.name}`);
            return;
        }

        setUploadedXlsxFile(null);
        setLoadedFileName(file.name);
        const text = await file.text();

        if (ext === ".json" && mode === "NHP_PRODUCT") {
            setNhpJsonText(text);
            setNhpPhase("IDLE");
            setNhpPercent(0);
            setNhpStageLabel(`Loaded JSON file: ${file.name}`);
            setFeedback(`Loaded NHP JSON file: ${file.name}`);
        } else {
            setMode("RAG_DOC");
            setDocumentTitle(file.name);
            setRawContent(text);
            setFeedback(`Loaded document file: ${file.name}`);
        }
    };

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        const runId = ++runSeqRef.current;
        setSubmitting(true);
        setFeedback(null);
        setIsError(false);

        try {
            if (mode === "RAG_DOC") {
                const payload: IngestPayload = {
                    source_system: sourceSystem,
                    target_system: targetSystem,
                    source_type: sourceType,
                    domain,
                    document_title: documentTitle,
                    raw_content: rawContent,
                    records_expected: recordsExpected,
                    chunk_size: chunkSize,
                    overlap,
                };

                const res = await fetch("api/ingest", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload),
                });
                if (!res.ok) {
                    throw new Error(await readErrorMessage(res, "Failed to dispatch ingestion job"));
                }
                const data = await res.json();
                if (!mountedRef.current || runSeqRef.current !== runId) return;
                setFeedback(`Dispatched ${data.job_id} (Celery Task: ${data.celery_task_id})`);
                onSubmitted(data.job_id);
            } else {
                setNhpPhase("QUEUED");
                setNhpPercent(5);
                setNhpStageLabel(
                    uploadedXlsxFile
                        ? `Uploading ${uploadedXlsxFile.name} & queuing async NHP ingest...`
                        : "Validating payload & queuing async NHP ingest..."
                );

                const startedAt = performance.now();
                let res: Response;

                if (uploadedXlsxFile) {
                    const formData = new FormData();
                    formData.append("file", uploadedXlsxFile);
                    formData.append("record_kind", "NHP_PRODUCT");
                    formData.append("sheet_name", xlsxSheetName.trim() || "NHP Price List");
                    formData.append("async_mode", "true");

                    res = await fetch("api/products/ingest/upload", {
                        method: "POST",
                        body: formData,
                    });
                } else {
                    let parsedProducts: unknown = null;
                    if (nhpJsonText.trim()) {
                        try {
                            parsedProducts = JSON.parse(nhpJsonText);
                        } catch {
                            throw new Error("Invalid JSON format in NHP Product Catalogue payload");
                        }
                    }

                    const bodyPayload = Array.isArray(parsedProducts)
                        ? {
                              products: parsedProducts,
                              sample_file_path: sampleFilePath,
                              async_mode: true,
                          }
                        : {
                              sample_file_path: sampleFilePath,
                              async_mode: true,
                          };

                    res = await fetch("api/products/ingest", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(bodyPayload),
                    });
                }

                if (!res.ok) {
                    throw new Error(await readErrorMessage(res, "Failed to ingest NHP products"));
                }
                const data = await res.json();
                if (!mountedRef.current || runSeqRef.current !== runId) return;

                if (data.job_id) {
                    setNhpPhase(
                        String(data.status || "QUEUED").toUpperCase() === "RUNNING"
                            ? "RUNNING"
                            : "QUEUED"
                    );
                    setNhpStageLabel(`Queued job ${data.job_id}...`);
                    setFeedback(`Queued NHP ingest job ${data.job_id}`);
                    await pollNhpIngestJob(String(data.job_id), startedAt, runId);
                } else {
                    const elapsedMs = Math.round(performance.now() - startedAt);
                    const summary: NhpIngestSummary = {
                        products_processed: Number(data.products_processed ?? 0),
                        chunks_indexed: Number(data.chunks_indexed ?? 0),
                        record_kind: data.record_kind ?? "NHP_PRODUCT",
                        elapsed_ms: elapsedMs,
                    };
                    setNhpPhase("COMPLETED");
                    setNhpPercent(100);
                    setNhpStageLabel(`Completed in ${elapsedMs} ms`);
                    setNhpSummary(summary);
                    setFeedback(
                        `Indexed ${summary.products_processed} NHP products (${summary.chunks_indexed} chunks, record_kind=${summary.record_kind})`
                    );
                    onNhpIngested?.(summary);
                }
            }
        } catch (err) {
            if (!mountedRef.current || runSeqRef.current !== runId) return;
            const msg = err instanceof Error ? err.message : "Unexpected error";
            setIsError(true);
            setFeedback(msg);
            if (mode === "NHP_PRODUCT") {
                setNhpPhase("FAILED");
                setNhpPercent((prev) => (prev > 0 ? prev : 15));
                setNhpStageLabel(`Failed: ${msg}`);
            }
        } finally {
            if (mountedRef.current && runSeqRef.current === runId) {
                setSubmitting(false);
            }
        }
    };

    const progressColor =
        nhpPhase === "COMPLETED"
            ? "#16a34a"
            : nhpPhase === "FAILED"
            ? "#dc2626"
            : nhpPhase === "QUEUED" || nhpPhase === "RUNNING"
            ? "#2563eb"
            : "#94a3b8";

    return (
        <form onSubmit={handleSubmit} style={styles.card}>
            <input
                ref={fileInputRef}
                type="file"
                onChange={handleFileUpload}
                style={{ display: "none" }}
            />

            <div style={styles.headerRow}>
                <div>
                    <h2 style={styles.title}>1. Upstream Ingestion & Data Contract</h2>
                    <p style={styles.subtitle}>
                        {mode === "RAG_DOC"
                            ? "Define source/target mapping, data quality parameters, and dispatch async Celery prep jobs."
                            : "Ingest NHP electrical products & price tiers (New Price, T3, T2, List Price) with record_kind = NHP_PRODUCT."}
                    </p>
                </div>
                <div style={styles.headerActions}>
                    <button
                        type="button"
                        onClick={() => triggerFilePicker(".txt")}
                        style={styles.uploadBtn}
                    >
                        Load .txt
                    </button>
                    <button
                        type="button"
                        onClick={() => triggerFilePicker(".md")}
                        style={styles.uploadBtn}
                    >
                        Load .md
                    </button>
                    <button
                        type="button"
                        onClick={() => triggerFilePicker(".json")}
                        style={styles.uploadBtn}
                    >
                        Load .json
                    </button>
                    <button
                        type="button"
                        onClick={() => triggerFilePicker(".xlsx")}
                        style={styles.uploadBtnPrimary}
                    >
                        Load .xlsx
                    </button>
                </div>
            </div>

            {loadedFileName && (
                <div style={styles.loadedBanner}>
                    <span>
                        Loaded file: <strong>{loadedFileName}</strong>
                        {uploadedXlsxFile
                            ? ` (${(uploadedXlsxFile.size / 1024).toFixed(1)} KB, multipart upload)`
                            : ""}
                    </span>
                    {uploadedXlsxFile && (
                        <button
                            type="button"
                            onClick={() => {
                                setUploadedXlsxFile(null);
                                setLoadedFileName(null);
                                setNhpStageLabel("Cleared .xlsx file; using JSON / sample fallback");
                            }}
                            style={styles.clearBtn}
                        >
                            Clear .xlsx
                        </button>
                    )}
                </div>
            )}

            <div style={styles.modeSwitchRow}>
                <span style={styles.modeLabel}>Record Kind / Ingestion Target:</span>
                <div style={styles.modeGroup}>
                    <button
                        type="button"
                        onClick={() => {
                            setMode("RAG_DOC");
                            setFeedback(null);
                            setIsError(false);
                        }}
                        style={{
                            ...styles.modeBtn,
                            ...(mode === "RAG_DOC" ? styles.modeBtnActive : styles.modeBtnInactive),
                        }}
                    >
                        RAG Document (RAG_DOC)
                    </button>
                    <button
                        type="button"
                        onClick={() => {
                            setMode("NHP_PRODUCT");
                            setFeedback(null);
                            setIsError(false);
                        }}
                        style={{
                            ...styles.modeBtn,
                            ...(mode === "NHP_PRODUCT" ? styles.modeBtnActive : styles.modeBtnInactive),
                        }}
                    >
                        NHP Product Catalogue (NHP_PRODUCT)
                    </button>
                </div>
            </div>

            {mode === "RAG_DOC" ? (
                <>
                    <div style={styles.grid2}>
                        <label style={styles.label}>
                            Source System (Upstream)
                            <input
                                style={styles.input}
                                value={sourceSystem}
                                onChange={(e) => setSourceSystem(e.target.value)}
                                required
                            />
                        </label>
                        <label style={styles.label}>
                            Target Store (Downstream)
                            <input
                                style={styles.input}
                                value={targetSystem}
                                onChange={(e) => setTargetSystem(e.target.value)}
                                required
                            />
                        </label>
                    </div>

                    <div style={styles.grid3}>
                        <label style={styles.label}>
                            Integration Channel
                            <select
                                style={styles.input}
                                value={sourceType}
                                onChange={(e) => setSourceType(e.target.value as SourceType)}
                            >
                                <option value="POLICY_DOC">POLICY_DOC (Unstructured)</option>
                                <option value="API_FEED">API_FEED (REST / JSON)</option>
                                <option value="SFTP_BATCH_FILE">SFTP_BATCH_FILE (Batch)</option>
                            </select>
                        </label>

                        <label style={styles.label}>
                            Domain Tag
                            <select
                                style={styles.input}
                                value={domain}
                                onChange={(e) => setDomain(e.target.value as DomainTag)}
                            >
                                <option value="INCIDENT_RUNBOOK">INCIDENT_RUNBOOK</option>
                                <option value="OPERATIONS_SOP">OPERATIONS_SOP</option>
                                <option value="PRODUCT_GUIDE">PRODUCT_GUIDE</option>
                                <option value="TRADE_COMPLIANCE">TRADE_COMPLIANCE</option>
                            </select>
                        </label>

                        <label style={styles.label}>
                            Expected Records
                            <input
                                type="number"
                                min={1}
                                style={styles.input}
                                value={recordsExpected}
                                onChange={(e) => setRecordsExpected(Number(e.target.value))}
                            />
                        </label>
                    </div>

                    <div style={styles.grid3}>
                        <label style={styles.label}>
                            Document / Feed Title
                            <input
                                style={styles.input}
                                value={documentTitle}
                                onChange={(e) => setDocumentTitle(e.target.value)}
                                required
                            />
                        </label>
                        <label style={styles.label}>
                            Chunk Size (words)
                            <input
                                type="number"
                                min={15}
                                max={1500}
                                style={styles.input}
                                value={chunkSize}
                                onChange={(e) => setChunkSize(Number(e.target.value))}
                            />
                        </label>
                        <label style={styles.label}>
                            Chunk Overlap (words)
                            <input
                                type="number"
                                min={0}
                                max={300}
                                style={styles.input}
                                value={overlap}
                                onChange={(e) => setOverlap(Number(e.target.value))}
                            />
                        </label>
                    </div>

                    <label style={styles.label}>
                        Raw Document / Payload Content
                        <textarea
                            rows={7}
                            style={styles.textarea}
                            value={rawContent}
                            onChange={(e) => setRawContent(e.target.value)}
                            required
                        />
                    </label>
                </>
            ) : (
                <>
                    <div style={styles.grid3}>
                        <label style={styles.label}>
                            Record Kind Tag
                            <input
                                style={{ ...styles.input, background: "#f8fafc" }}
                                value="NHP_PRODUCT"
                                readOnly
                            />
                        </label>
                        <label style={styles.label}>
                            Excel Sheet Name (.xlsx)
                            <input
                                style={styles.input}
                                value={xlsxSheetName}
                                onChange={(e) => setXlsxSheetName(e.target.value)}
                                placeholder="NHP Price List"
                            />
                        </label>
                        <label style={styles.label}>
                            Sample JSON Fallback Path
                            <input
                                style={styles.input}
                                value={sampleFilePath}
                                onChange={(e) => setSampleFilePath(e.target.value)}
                            />
                        </label>
                    </div>

                    <label style={styles.label}>
                        NHP Product Catalogue JSON Payload (used when no .xlsx file is attached)
                        <textarea
                            rows={8}
                            style={styles.textarea}
                            value={nhpJsonText}
                            onChange={(e) => setNhpJsonText(e.target.value)}
                        />
                    </label>

                    <div style={styles.progressBox}>
                        <div style={styles.progressTop}>
                            <span style={styles.progressTitle}>NHP Product Ingestion Progress</span>
                            <span style={{ ...styles.progressPct, color: progressColor }}>
                                {nhpPercent}%
                            </span>
                        </div>
                        <div style={styles.progressTrack}>
                            <div
                                style={{
                                    ...styles.progressFill,
                                    width: `${nhpPercent}%`,
                                    background: progressColor,
                                }}
                            />
                        </div>
                        <div style={styles.progressStage}>{nhpStageLabel}</div>

                        {nhpSummary && (
                            <div style={styles.summaryStrip}>
                                {nhpSummary.job_id && (
                                    <span>Job: <strong>{nhpSummary.job_id}</strong></span>
                                )}
                                <span>Products: <strong>{nhpSummary.products_processed}</strong></span>
                                <span>Chunks: <strong>{nhpSummary.chunks_indexed}</strong></span>
                                <span>Kind: <strong>{nhpSummary.record_kind}</strong></span>
                                {typeof nhpSummary.elapsed_ms === "number" && (
                                    <span>Duration: <strong>{nhpSummary.elapsed_ms} ms</strong></span>
                                )}
                            </div>
                        )}
                    </div>
                </>
            )}

            <div style={styles.footerRow}>
                <button type="submit" disabled={submitting} style={styles.primaryBtn}>
                    {submitting
                        ? "Processing..."
                        : mode === "RAG_DOC"
                        ? "Trigger Celery Data Prep Job"
                        : uploadedXlsxFile
                        ? `Ingest Excel (${uploadedXlsxFile.name})`
                        : "Ingest NHP Products (NHP_PRODUCT)"}
                </button>
                {mode === "NHP_PRODUCT" && (
                    <button
                        type="button"
                        onClick={() => {
                            runSeqRef.current += 1;
                            setSubmitting(false);
                            setUploadedXlsxFile(null);
                            setLoadedFileName(null);
                            setNhpJsonText(SAMPLE_NHP_JSON);
                            setNhpPhase("IDLE");
                            setNhpPercent(0);
                            setNhpStageLabel("Reset to sample NHP JSON payload");
                        }}
                        style={styles.secondaryBtn}
                    >
                        Reset Sample JSON
                    </button>
                )}
                {feedback && (
                    <span style={{ ...styles.feedback, color: isError ? "#b91c1c" : "#0f766e" }}>
                        {feedback}
                    </span>
                )}
            </div>
        </form>
    );
};

const styles: Record<string, React.CSSProperties> = {
    card: {
        background: "#ffffff",
        border: "1px solid #e2e8f0",
        borderRadius: 10,
        padding: 20,
        display: "flex",
        flexDirection: "column",
        gap: 14,
    },
    headerRow: {
        display: "flex",
        justifyContent: "space-between",
        alignItems: "flex-start",
        flexWrap: "wrap",
        gap: 12,
    },
    headerActions: {
        display: "flex",
        gap: 6,
        flexWrap: "wrap",
    },
    title: { margin: 0, fontSize: 18, color: "#0f172a" },
    subtitle: { margin: "4px 0 0", fontSize: 13, color: "#475569" },
    uploadBtn: {
        background: "#f1f5f9",
        color: "#0f172a",
        border: "1px solid #cbd5e1",
        borderRadius: 6,
        padding: "7px 11px",
        fontSize: 12.5,
        fontWeight: 600,
        cursor: "pointer",
        whiteSpace: "nowrap",
    },
    uploadBtnPrimary: {
        background: "#eff6ff",
        color: "#1d4ed8",
        border: "1px solid #93c5fd",
        borderRadius: 6,
        padding: "7px 11px",
        fontSize: 12.5,
        fontWeight: 600,
        cursor: "pointer",
        whiteSpace: "nowrap",
    },
    loadedBanner: {
        display: "flex",
        justifyContent: "space-between",
        alignItems: "center",
        padding: "8px 12px",
        borderRadius: 6,
        background: "#f0fdf4",
        border: "1px solid #bbf7d0",
        fontSize: 12.5,
        color: "#166534",
    },
    clearBtn: {
        background: "#ffffff",
        color: "#991b1b",
        border: "1px solid #fca5a5",
        borderRadius: 4,
        padding: "3px 8px",
        fontSize: 12,
        fontWeight: 600,
        cursor: "pointer",
    },
    modeSwitchRow: {
        display: "flex",
        flexWrap: "wrap",
        alignItems: "center",
        gap: 10,
        padding: "10px 12px",
        background: "#f8fafc",
        border: "1px solid #e2e8f0",
        borderRadius: 8,
    },
    modeLabel: {
        fontSize: 13,
        fontWeight: 600,
        color: "#334155",
    },
    modeGroup: {
        display: "flex",
        gap: 8,
        flexWrap: "wrap",
    },
    modeBtn: {
        borderRadius: 6,
        padding: "6px 12px",
        fontSize: 13,
        fontWeight: 600,
        cursor: "pointer",
    },
    modeBtnActive: {
        background: "#0f172a",
        color: "#ffffff",
        border: "1px solid #0f172a",
    },
    modeBtnInactive: {
        background: "#ffffff",
        color: "#334155",
        border: "1px solid #cbd5e1",
    },
    grid2: {
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
        gap: 12,
    },
    grid3: {
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
        gap: 12,
    },
    label: {
        display: "flex",
        flexDirection: "column",
        gap: 6,
        fontSize: 13,
        fontWeight: 600,
        color: "#334155",
    },
    input: {
        padding: "8px 10px",
        borderRadius: 6,
        border: "1px solid #cbd5e1",
        fontSize: 14,
        color: "#0f172a",
        background: "#fff",
    },
    textarea: {
        padding: "10px 12px",
        borderRadius: 6,
        border: "1px solid #cbd5e1",
        fontSize: 13,
        fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
        color: "#0f172a",
        background: "#f8fafc",
    },
    progressBox: {
        background: "#f8fafc",
        border: "1px solid #e2e8f0",
        borderRadius: 8,
        padding: "12px 14px",
        display: "flex",
        flexDirection: "column",
        gap: 6,
    },
    progressTop: {
        display: "flex",
        justifyContent: "space-between",
        alignItems: "center",
        fontSize: 13,
        fontWeight: 700,
        color: "#0f172a",
    },
    progressTitle: { fontSize: 13, fontWeight: 700, color: "#0f172a" },
    progressPct: { fontSize: 13, fontWeight: 700 },
    progressTrack: {
        width: "100%",
        height: 8,
        background: "#e2e8f0",
        borderRadius: 999,
        overflow: "hidden",
    },
    progressFill: {
        height: "100%",
        borderRadius: 999,
        transition: "width 0.25s ease, background-color 0.2s ease",
    },
    progressStage: { fontSize: 12, color: "#475569" },
    summaryStrip: {
        display: "flex",
        flexWrap: "wrap",
        gap: 14,
        fontSize: 12,
        color: "#0f172a",
        paddingTop: 4,
    },
    footerRow: {
        display: "flex",
        alignItems: "center",
        gap: 12,
        flexWrap: "wrap",
    },
    primaryBtn: {
        background: "#1d4ed8",
        color: "#ffffff",
        border: "none",
        borderRadius: 6,
        padding: "10px 16px",
        fontSize: 14,
        fontWeight: 600,
        cursor: "pointer",
    },
    secondaryBtn: {
        background: "#f1f5f9",
        color: "#0f172a",
        border: "1px solid #cbd5e1",
        borderRadius: 6,
        padding: "10px 14px",
        fontSize: 13,
        fontWeight: 600,
        cursor: "pointer",
    },
    feedback: { fontSize: 13, fontWeight: 500 },
};
