import React from "react";
import { JobSummary } from "../types";

interface Props {
    jobs: JobSummary[];
    selectedJobId: string | null;
    onSelectJob: (jobId: string | null) => void;
}

const badgeStyle = (status: JobSummary["status"]): React.CSSProperties => {
    const map: Record<JobSummary["status"], { bg: string; fg: string }> = {
        COMPLETED: { bg: "#dcfce7", fg: "#166534" },
        RUNNING: { bg: "#dbeafe", fg: "#1e40af" },
        QUEUED: { bg: "#fef9c3", fg: "#854d0e" },
        FAILED: { bg: "#fee2e2", fg: "#991b1b" },
    };
    const c = map[status];
    return {
        background: c.bg,
        color: c.fg,
        padding: "3px 8px",
        borderRadius: 999,
        fontSize: 12,
        fontWeight: 700,
        display: "inline-block",
    };
};

const getPipelineProgress = (job: JobSummary): { percent: number; color: string } => {
    if (job.status === "COMPLETED") {
        return { percent: 100, color: "#16a34a" };
    }

    const stage = job.stage || "";
    let stepPercent = job.status === "QUEUED" ? 5 : 15;

    if (stage.startsWith("1/5")) stepPercent = 20;
    else if (stage.startsWith("2/5")) stepPercent = 40;
    else if (stage.startsWith("3/5")) stepPercent = 60;
    else if (stage.startsWith("4/5")) stepPercent = 80;
    else if (stage.startsWith("5/5")) stepPercent = 95;

    if (job.status === "FAILED") {
        return { percent: stepPercent, color: "#dc2626" };
    }
    if (job.status === "QUEUED") {
        return { percent: stepPercent, color: "#eab308" };
    }
    return { percent: stepPercent, color: "#2563eb" };
};

export const JobMonitor: React.FC<Props> = ({
                                                jobs,
                                                selectedJobId,
                                                onSelectJob,
                                            }) => {
    return (
        <div style={styles.card}>
            <div style={styles.topRow}>
                <div>
                    <h2 style={styles.title}>2. Celery Pipeline & Reconciliation Monitor</h2>
                    <p style={styles.subtitle}>
                        Click a row to filter RAG chunks by job_id. Click again to clear filter.
                    </p>
                </div>
                {selectedJobId && (
                    <button onClick={() => onSelectJob(null)} style={styles.clearBtn}>
                        Clear Filter ({selectedJobId})
                    </button>
                )}
            </div>

            <div style={{ overflowX: "auto" }}>
                <table style={styles.table}>
                    <thead>
                    <tr>
                        <th style={styles.th}>Job / Task</th>
                        <th style={styles.th}>Flow & Domain</th>
                        <th style={styles.th}>Status</th>
                        <th style={{ ...styles.th, minWidth: 220 }}>Pipeline Progress</th>
                        <th style={styles.th}>Reconciliation</th>
                        <th style={styles.th}>DQ Score</th>
                        <th style={styles.th}>Chunks</th>
                    </tr>
                    </thead>
                    <tbody>
                    {jobs.length === 0 ? (
                        <tr>
                            <td colSpan={7} style={styles.empty}>
                                No ingestion jobs yet. Dispatch one above to test the pipeline.
                            </td>
                        </tr>
                    ) : (
                        jobs.map((job) => {
                            const active = selectedJobId === job.job_id;
                            const progress = getPipelineProgress(job);
                            return (
                                <tr
                                    key={job.job_id}
                                    onClick={() => onSelectJob(active ? null : job.job_id)}
                                    style={{
                                        ...styles.tr,
                                        background: active ? "#eff6ff" : "#ffffff",
                                    }}
                                >
                                    <td style={styles.td}>
                                        <div style={{ fontWeight: 700 }}>{job.job_id}</div>
                                        <div style={styles.monoSmall}>
                                            {job.celery_task_id ? job.celery_task_id.slice(0, 12) : "pending"}
                                        </div>
                                    </td>
                                    <td style={styles.td}>
                                        <div style={{ fontWeight: 600 }}>{job.document_title}</div>
                                        <div style={styles.mutedSmall}>
                                            {job.source_system} → {job.target_system} • {job.domain}
                                        </div>
                                    </td>
                                    <td style={styles.td}>
                                        <span style={badgeStyle(job.status)}>{job.status}</span>
                                    </td>
                                    <td style={styles.td}>
                                        <div style={styles.progressHeader}>
                                            <span style={styles.stageText}>{job.stage}</span>
                                            <span style={{ ...styles.percentText, color: progress.color }}>
                                                {progress.percent}%
                                            </span>
                                        </div>
                                        <div style={styles.progressTrack}>
                                            <div
                                                style={{
                                                    ...styles.progressFill,
                                                    width: `${progress.percent}%`,
                                                    background: progress.color,
                                                }}
                                            />
                                        </div>
                                        {job.error_message && (
                                            <div style={{ color: "#b91c1c", fontSize: 12, marginTop: 4 }}>
                                                {job.error_message}
                                            </div>
                                        )}
                                    </td>
                                    <td style={styles.td}>
                                        {job.records_processed} / {job.records_expected}
                                    </td>
                                    <td style={styles.td}>{job.dq_score}%</td>
                                    <td style={styles.td}>{job.chunks_created}</td>
                                </tr>
                            );
                        })
                    )}
                    </tbody>
                </table>
            </div>
        </div>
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
    topRow: {
        display: "flex",
        justifyContent: "space-between",
        alignItems: "center",
        gap: 12,
        flexWrap: "wrap",
    },
    title: { margin: 0, fontSize: 18, color: "#0f172a" },
    subtitle: { margin: "4px 0 0", fontSize: 13, color: "#475569" },
    clearBtn: {
        background: "#f1f5f9",
        border: "1px solid #cbd5e1",
        borderRadius: 6,
        padding: "6px 10px",
        fontSize: 12,
        cursor: "pointer",
    },
    table: { width: "100%", borderCollapse: "collapse", fontSize: 13 },
    th: {
        textAlign: "left",
        padding: "10px 8px",
        borderBottom: "2px solid #e2e8f0",
        color: "#475569",
        fontWeight: 700,
    },
    tr: { cursor: "pointer", borderBottom: "1px solid #f1f5f9" },
    td: { padding: "10px 8px", verticalAlign: "top", color: "#0f172a" },
    progressHeader: {
        display: "flex",
        justifyContent: "space-between",
        alignItems: "baseline",
        gap: 8,
        marginBottom: 5,
    },
    stageText: { fontSize: 12, color: "#1e293b", lineHeight: 1.35 },
    percentText: { fontSize: 12, fontWeight: 700, flexShrink: 0 },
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
        transition: "width 0.3s ease, background-color 0.2s ease",
    },
    monoSmall: {
        fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
        fontSize: 11,
        color: "#64748b",
    },
    mutedSmall: { fontSize: 12, color: "#64748b", marginTop: 2 },
    empty: { textAlign: "center", padding: 24, color: "#64748b" },
};
