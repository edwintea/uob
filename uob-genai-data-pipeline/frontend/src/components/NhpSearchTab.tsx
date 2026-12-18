import React, { useEffect, useMemo, useRef, useState } from "react";

export interface ProductSpec {
  voltage?: string | null;
  voltage_raw?: string | null;
  voltage_norm?: string | null;
  current_a?: number | null;
  phases?: number | null;
  breaking_ka?: number | null;
  ip_rating?: string | null;
  mounting?: string | null;
}

export interface PriceTierInfo {
  new_price?: number | null;
  t3_price?: number | null;
  t2_price?: number | null;
  list_price?: number | null;
  lowest_price?: number | null;
  highest_price?: number | null;
  lowest_tier?: string | null;
  highest_tier?: string | null;
  tier_spread?: number | null;
}

export interface ProductSearchItem {
  record_key?: string | null;
  product_name: string;
  sku: string;
  model_number: string;
  brand: string;
  supplier?: string;
  specifications: ProductSpec;
  detected_specs_count?: number;
  price_tiers?: PriceTierInfo | null;
  datasheet_url?: string | null;
  is_exact_match: boolean;
  matched_count?: number;
  query_spec_count?: number;
  differences: string[];
  match_explanation: string;
  distance?: number | null;
}

export type SortOption = "match" | "price_asc" | "price_desc" | "sku";

export interface CompareRow {
  attribute: string;
  model_a: unknown;
  model_b: unknown;
  same: boolean;
}

export interface SearchResponse {
  query: string;
  sort_by?: SortOption;
  top_k?: number;
  query_spec_count?: number;
  response_time_ms: number;
  timing_ms?: {
    lexical?: number;
    vector?: number;
    total?: number;
  };
  cache_hit?: boolean;
  exact_match_found: boolean;
  fallback_broad_search?: boolean;
  compare_intent?: boolean;
  notice?: string | null;
  compared_skus?: string[];
  comparison?: CompareRow[];
  differences_count?: number;
  results: ProductSearchItem[];
}

export interface CompareState {
  skuA: string;
  skuB: string;
  rows: CompareRow[];
}

interface ChatTurn {
  id: string;
  query: string;
  topN: number;
  sortBy: SortOption;
  status: string;
  error?: string;
  searchData: SearchResponse | null;
  compareState: CompareState | null;
  showRawCards: boolean;
  pageSize: number;
  page: number;
}

const PRICE_ATTRIBUTES = new Set([
  "new_price",
  "t3_price",
  "t2_price",
  "list_price",
  "lowest_price",
  "highest_price",
  "tier_spread",
]);

const controlInputStyle: React.CSSProperties = {
  height: 36,
  padding: "0 10px",
  boxSizing: "border-box",
  border: "1px solid #cbd5e1",
  borderRadius: 8,
  background: "#fff",
  fontSize: 13,
  color: "#0f172a",
};

const chipButtonStyle: React.CSSProperties = {
  height: 28,
  padding: "0 10px",
  boxSizing: "border-box",
  border: "1px solid #cbd5e1",
  borderRadius: 6,
  background: "#fff",
  color: "#0f172a",
  fontSize: 12,
  fontWeight: 500,
  cursor: "pointer",
  whiteSpace: "nowrap",
};

function escapeHtml(val: unknown): string {
  return String(val ?? "-")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatMoney(val: number | null | undefined): string | null {
  if (
    val == null ||
    Number.isNaN(Number(val)) ||
    !Number.isFinite(Number(val)) ||
    Number(val) < 0
  ) {
    return null;
  }
  return Number(val).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function getPriceTierEntries(
  tiers?: PriceTierInfo | null
): Array<{ label: string; value: string }> {
  if (!tiers) return [];
  const defs: Array<[string, number | null | undefined]> = [
    ["New Price", tiers.new_price],
    ["T3", tiers.t3_price],
    ["T2", tiers.t2_price],
    ["List Price", tiers.list_price],
    ["Lowest", tiers.lowest_price],
    ["Highest", tiers.highest_price],
    ["Spread", tiers.tier_spread],
  ];

  return defs
    .map(([label, raw]) => ({ label, formatted: formatMoney(raw) }))
    .filter((entry): entry is { label: string; formatted: string } => entry.formatted !== null)
    .map(({ label, formatted }) => ({ label, value: formatted }));
}

function getSortPrice(item: ProductSearchItem): number | null {
  const tiers = item.price_tiers;
  if (!tiers) return null;
  for (const raw of [
    tiers.new_price,
    tiers.lowest_price,
    tiers.t3_price,
    tiers.t2_price,
    tiers.list_price,
  ]) {
    if (
      raw != null &&
      !Number.isNaN(Number(raw)) &&
      Number.isFinite(Number(raw)) &&
      Number(raw) >= 0
    ) {
      return Number(raw);
    }
  }
  return null;
}

function sortItemsClient(items: ProductSearchItem[], sortBy: SortOption): ProductSearchItem[] {
  const copy = [...items];
  copy.sort((a, b) => {
    if (sortBy === "sku") return a.sku.localeCompare(b.sku);
    if (sortBy === "price_asc" || sortBy === "price_desc") {
      const pa = getSortPrice(a);
      const pb = getSortPrice(b);
      if (pa === null && pb === null) return a.sku.localeCompare(b.sku);
      if (pa === null) return 1;
      if (pb === null) return -1;
      return sortBy === "price_asc" ? pa - pb : pb - pa;
    }
    if (a.is_exact_match !== b.is_exact_match) return a.is_exact_match ? -1 : 1;
    const matchDiff = (b.matched_count ?? 0) - (a.matched_count ?? 0);
    if (matchDiff !== 0) return matchDiff;
    const diffCount = a.differences.length - b.differences.length;
    if (diffCount !== 0) return diffCount;
    const specDiff = (b.detected_specs_count ?? 0) - (a.detected_specs_count ?? 0);
    if (specDiff !== 0) return specDiff;
    const da = a.distance ?? 9999;
    const db = b.distance ?? 9999;
    if (da !== db) return da - db;
    return a.sku.localeCompare(b.sku);
  });
  return copy;
}

function sortCompareRows(rows: CompareRow[]): CompareRow[] {
  return [...rows].sort((a, b) => Number(a.same) - Number(b.same));
}

function formatCompareValue(attribute: string, value: unknown): string {
  if (PRICE_ATTRIBUTES.has(attribute)) {
    const num = typeof value === "number" ? value : Number(value);
    return formatMoney(Number.isFinite(num) ? num : null) ?? "-";
  }
  return String(value ?? "-");
}

function resolveDatasheetHref(
  datasheetUrl: string | null | undefined,
  apiBaseUrl: string,
  sku: string
): string {
  const cleanBase = apiBaseUrl.trim().replace(/\/+$/, "");
  const rawUrl = (datasheetUrl || "").trim();
  if (rawUrl) {
    if (/^https?:\/\//i.test(rawUrl)) return rawUrl;
    const cleanPath = rawUrl.startsWith("/") ? rawUrl : `/${rawUrl}`;
    return cleanBase ? `${cleanBase}${cleanPath}` : cleanPath;
  }
  const encodedSku = encodeURIComponent(sku.trim());
  return cleanBase
    ? `${cleanBase}/api/products/${encodedSku}/datasheet.pdf`
    : `/api/products/${encodedSku}/datasheet.pdf`;
}

function formatSpecs(spec: ProductSpec): string {
  const voltage = spec.voltage ?? spec.voltage_raw ?? spec.voltage_norm ?? "-";
  return [
    `Voltage: ${voltage}`,
    `Current: ${spec.current_a ?? "-"}A`,
    `Phases: ${spec.phases ?? "-"}`,
    `Breaking: ${spec.breaking_ka ?? "-"}kA`,
    `IP: ${spec.ip_rating || "-"}`,
    `Mount: ${spec.mounting || "-"}`,
  ].join(" | ");
}

function renderPriceTiersHtml(tiers?: PriceTierInfo | null): string {
  const entries = getPriceTierEntries(tiers);
  if (entries.length === 0) return '<span class="muted">-</span>';
  const badges = entries
    .map(
      (e) =>
        `<span class="tier-chip"><strong>${escapeHtml(e.label)}:</strong> ${escapeHtml(e.value)}</span>`
    )
    .join(" ");
  return `<div class="tier-list">${badges}</div>`;
}

function openPdfPrintWindow(params: {
  title: string;
  apiBaseUrl: string;
  searchData: SearchResponse | null;
  compareState: CompareState | null;
}): void {
  const { title, apiBaseUrl, searchData, compareState } = params;
  const generatedAt = new Date().toLocaleString();

  const searchHtml = searchData
    ? `
      <section>
        <h2>1. Product Search Results</h2>
        <div class="meta">
          <div><strong>Query:</strong> ${escapeHtml(searchData.query)}</div>
          <div><strong>Sort:</strong> ${escapeHtml(searchData.sort_by || "match")}</div>
          <div><strong>Response Time:</strong> ${escapeHtml(searchData.response_time_ms)} ms</div>
          <div><strong>Exact Match Found:</strong> ${searchData.exact_match_found ? "Yes" : "No"}</div>
          ${searchData.notice ? `<div><strong>Notice:</strong> ${escapeHtml(searchData.notice)}</div>` : ""}
        </div>
        <table>
          <thead>
            <tr>
              <th>SKU / Model</th>
              <th>Product</th>
              <th>Match &amp; Differences</th>
              <th>Specifications</th>
              <th>Price Tiers</th>
              <th>Datasheet</th>
            </tr>
          </thead>
          <tbody>
            ${searchData.results
              .map((item) => {
                const diffsHtml =
                  item.differences?.length > 0
                    ? `<ul class="diffs">${item.differences.map((d) => `<li>${escapeHtml(d)}</li>`).join("")}</ul>`
                    : "";
                const href = resolveDatasheetHref(item.datasheet_url, apiBaseUrl, item.sku);
                return `
                  <tr>
                    <td><strong>${escapeHtml(item.sku)}</strong><br/><span class="muted">${escapeHtml(item.model_number)}</span></td>
                    <td><strong>${escapeHtml(item.product_name)}</strong><br/><span class="muted">${escapeHtml(item.brand)}</span></td>
                    <td><strong>${item.is_exact_match ? "Exact Match" : "Alternative"}</strong><div class="small">${escapeHtml(item.match_explanation)}</div>${diffsHtml}</td>
                    <td class="small">${escapeHtml(formatSpecs(item.specifications))}</td>
                    <td class="small">${renderPriceTiersHtml(item.price_tiers)}</td>
                    <td class="small"><a href="${escapeHtml(href)}" target="_blank" rel="noreferrer">Open Datasheet PDF</a></td>
                  </tr>
                `;
              })
              .join("")}
          </tbody>
        </table>
      </section>
    `
    : "";

  const compareHtml =
    compareState && compareState.rows.length > 0
      ? `
      <section>
        <h2>2. Model Comparison (${escapeHtml(compareState.skuA)} vs. ${escapeHtml(compareState.skuB)})</h2>
        <table>
          <thead>
            <tr><th>Attribute</th><th>${escapeHtml(compareState.skuA)}</th><th>${escapeHtml(compareState.skuB)}</th><th>Status</th></tr>
          </thead>
          <tbody>
            ${sortCompareRows(compareState.rows)
              .map(
                (row) => `
                  <tr class="${row.same ? "" : "diff-row"}">
                    <td><strong>${escapeHtml(row.attribute)}</strong></td>
                    <td>${escapeHtml(formatCompareValue(row.attribute, row.model_a))}</td>
                    <td>${escapeHtml(formatCompareValue(row.attribute, row.model_b))}</td>
                    <td>${row.same ? "Same" : "Different"}</td>
                  </tr>
                `
              )
              .join("")}
          </tbody>
        </table>
      </section>
    `
      : "";

  const html = `<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"/><title>${escapeHtml(title)}</title>
  <style>
    body{font-family:Arial,Helvetica,sans-serif;color:#111827;margin:24px;line-height:1.45}
    h1{font-size:19px;margin:0 0 4px}.sub{font-size:12px;color:#4b5563;margin-bottom:16px}
    h2{font-size:15px;margin:20px 0 8px;border-bottom:1px solid #d1d5db;padding-bottom:4px}
    .meta{background:#f9fafb;border:1px solid #e5e7eb;border-radius:6px;padding:10px 12px;font-size:12px;margin-bottom:12px}
    table{width:100%;border-collapse:collapse;font-size:12px;margin-bottom:16px}
    th,td{border:1px solid #d1d5db;padding:7px 8px;text-align:left;vertical-align:top}
    th{background:#111827;color:#fff}tr.diff-row td{background:#fffbeb}
    .muted{color:#6b7280;font-size:11px}.small{font-size:11px}
    .tier-list{display:flex;flex-wrap:wrap;gap:4px}
    .tier-chip{background:#eff6ff;border:1px solid #bfdbfe;color:#1e3a8a;border-radius:4px;padding:1px 5px;font-size:10px}
    .diffs{margin:4px 0 0 16px;padding:0;color:#9a3412;font-size:11px}
  </style></head><body>
  <h1>${escapeHtml(title)}</h1><div class="sub">Generated: ${escapeHtml(generatedAt)}</div>
  ${searchHtml}${compareHtml}
  <script>window.onload=function(){window.print();};</script></body></html>`;

  const win = window.open("", "_blank", "width=960,height=720");
  if (!win) {
    alert("Pop-up was blocked by the browser. Please allow pop-ups to export PDF.");
    return;
  }
  win.document.open();
  win.document.write(html);
  win.document.close();
}

function isCompareSentence(text: string): boolean {
  const q = ` ${text.toLowerCase().replace(/\s+/g, " ").trim()} `;
  return [
    "what is the difference between these two product models",
    "what is the difference between",
    "difference between",
    "compare two product models",
    "compare these two",
    "compare models",
    " vs ",
    " versus ",
  ].some((p) => q.includes(p));
}

const CompareTableBlock: React.FC<{
  compareState: CompareState;
  apiBaseUrl: string;
  onExportPdf: () => void;
  extraAction?: React.ReactNode;
}> = ({ compareState, apiBaseUrl, onExportPdf, extraAction }) => {
  const diffCount = compareState.rows.filter((r) => !r.same).length;
  void apiBaseUrl;

  return (
    <div style={{ border: "1px solid #e2e8f0", borderRadius: 10, padding: 12, background: "#fff" }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 8,
          flexWrap: "wrap",
          marginBottom: 8,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <strong style={{ fontSize: 13 }}>
            Compare Two Models: {compareState.skuA} vs. {compareState.skuB}
          </strong>
          <span
            style={{
              fontSize: 11,
              padding: "2px 8px",
              borderRadius: 999,
              background: diffCount > 0 ? "#fef3c7" : "#dcfce7",
              color: diffCount > 0 ? "#92400e" : "#166534",
              fontWeight: 600,
            }}
          >
            {diffCount} Different
          </span>
          {extraAction}
        </div>
        <button type="button" onClick={onExportPdf} style={chipButtonStyle}>
          Export Compare PDF
        </button>
      </div>

      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
        <thead>
          <tr>
            <th style={{ border: "1px solid #e2e8f0", padding: 6, textAlign: "left", background: "#f8fafc" }}>Attribute</th>
            <th style={{ border: "1px solid #e2e8f0", padding: 6, textAlign: "left", background: "#f8fafc" }}>{compareState.skuA}</th>
            <th style={{ border: "1px solid #e2e8f0", padding: 6, textAlign: "left", background: "#f8fafc" }}>{compareState.skuB}</th>
            <th style={{ border: "1px solid #e2e8f0", padding: 6, textAlign: "left", background: "#f8fafc" }}>Status</th>
          </tr>
        </thead>
        <tbody>
          {compareState.rows.map((row) => (
            <tr key={row.attribute} style={{ background: row.same ? "#fff" : "#fffbeb" }}>
              <td style={{ border: "1px solid #e2e8f0", padding: 6, fontWeight: row.same ? 400 : 600 }}>
                {row.attribute}
              </td>
              <td style={{ border: "1px solid #e2e8f0", padding: 6 }}>
                {formatCompareValue(row.attribute, row.model_a)}
              </td>
              <td style={{ border: "1px solid #e2e8f0", padding: 6 }}>
                {formatCompareValue(row.attribute, row.model_b)}
              </td>
              <td
                style={{
                  border: "1px solid #e2e8f0",
                  padding: 6,
                  color: row.same ? "#15803d" : "#92400e",
                  fontWeight: row.same ? 400 : 600,
                }}
              >
                {row.same ? "Same" : "Different"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
};

export const NhpSearchTab: React.FC<{ apiBaseUrl?: string; defaultTopN?: number }> = ({
  apiBaseUrl = "",
  defaultTopN = 10,
}) => {
  const [query, setQuery] = useState("");
  const [topN, setTopN] = useState<number>(defaultTopN);
  const [sortBy, setSortBy] = useState<SortOption>("match");
  const [skuA, setSkuA] = useState("ISOSO532PG");
  const [skuB, setSkuB] = useState("ISOC532PG");
  const [showCompareDrawer, setShowCompareDrawer] = useState(false);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [loading, setLoading] = useState(false);

  const threadEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    threadEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns.length, loading]);

  const latestTurnWithData = useMemo(() => {
    for (let i = turns.length - 1; i >= 0; i -= 1) {
      const t = turns[i];
      if (t.searchData || t.compareState) return t;
    }
    return null;
  }, [turns]);

  const latestCompareState = useMemo(() => {
    for (let i = turns.length - 1; i >= 0; i -= 1) {
      if (turns[i].compareState) return turns[i].compareState;
    }
    return null;
  }, [turns]);

  const updateTurn = (turnId: string, updater: (t: ChatTurn) => ChatTurn) => {
    setTurns((prev) => prev.map((t) => (t.id === turnId ? updater(t) : t)));
  };

  const runCompare = async (cleanA: string, cleanB: string, labelQuery?: string) => {
    const turnId = `cmp-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    const promptText = labelQuery || `Compare ${cleanA} vs ${cleanB}`;
    setLoading(true);
    try {
      const res = await fetch(`${apiBaseUrl}/api/products/compare`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sku_a: cleanA, sku_b: cleanB }),
      });
      if (!res.ok) throw new Error(`Compare failed (${res.status})`);
      const data = await res.json();
      const sortedRows = sortCompareRows(data.comparison || []);
      const diffCount = sortedRows.filter((r: CompareRow) => !r.same).length;
      const cmp: CompareState = { skuA: cleanA, skuB: cleanB, rows: sortedRows };
      setSkuA(cleanA);
      setSkuB(cleanB);
      setTurns((prev) => [
        ...prev,
        {
          id: turnId,
          query: promptText,
          topN,
          sortBy,
          status: `Compared ${cleanA} vs. ${cleanB} (${diffCount} differences).`,
          searchData: null,
          compareState: cmp,
          showRawCards: false,
          pageSize: 5,
          page: 1,
        },
      ]);
    } catch (err) {
      setTurns((prev) => [
        ...prev,
        {
          id: turnId,
          query: promptText,
          topN,
          sortBy,
          status: "Comparison failed",
          error: err instanceof Error ? err.message : "Failed to compare models.",
          searchData: null,
          compareState: null,
          showRawCards: false,
          pageSize: 5,
          page: 1,
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = query.trim();
    if (!trimmed || loading) return;

    const compareSentence = isCompareSentence(trimmed);
    const contextSkus =
      compareSentence && skuA.trim() && skuB.trim()
        ? [skuA.trim().toUpperCase(), skuB.trim().toUpperCase()]
        : undefined;

    const turnId = `turn-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    const clampedTopN = Math.min(100, Math.max(1, Number(topN) || 10));

    setQuery("");
    setLoading(true);
    try {
      const res = await fetch(`${apiBaseUrl}/api/products/search`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          query: trimmed,
          top_k: clampedTopN,
          top_n: clampedTopN,
          sort_by: sortBy,
          context_skus: contextSkus,
        }),
      });
      if (!res.ok) throw new Error(`Search failed (${res.status})`);
      const data: SearchResponse = await res.json();

      let nextCompare: CompareState | null = null;
      let statusText = `Fetched ${data.results.length} results in ${data.response_time_ms} ms | Exact Match: ${
        data.exact_match_found ? "Yes" : "No"
      }`;

      if (data.comparison && data.comparison.length > 0 && data.compared_skus?.length === 2) {
        const [firstSku, secondSku] = data.compared_skus;
        const sortedRows = sortCompareRows(data.comparison);
        nextCompare = { skuA: firstSku, skuB: secondSku, rows: sortedRows };
        setSkuA(firstSku);
        setSkuB(secondSku);
        statusText = `Compared ${firstSku} vs. ${secondSku} in ${data.response_time_ms} ms (${
          data.differences_count ?? sortedRows.filter((r) => !r.same).length
        } differences).`;
      } else if (data.compare_intent) {
        setShowCompareDrawer(true);
        statusText = data.notice || "Please select or enter two SKUs to compare models.";
      }

      setTurns((prev) => [
        ...prev,
        {
          id: turnId,
          query: trimmed,
          topN: clampedTopN,
          sortBy,
          status: statusText,
          searchData: data,
          compareState: nextCompare,
          showRawCards: false,
          pageSize: 5,
          page: 1,
        },
      ]);
    } catch (err) {
      setTurns((prev) => [
        ...prev,
        {
          id: turnId,
          query: trimmed,
          topN: clampedTopN,
          sortBy,
          status: "Search failed",
          error: err instanceof Error ? err.message : "Failed to search catalogue.",
          searchData: null,
          compareState: null,
          showRawCards: false,
          pageSize: 5,
          page: 1,
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "calc(100vh - 110px)", minHeight: 540, background: "#f8fafc", borderRadius: 12, border: "1px solid #e2e8f0", overflow: "hidden" }}>
      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, padding: "12px 16px", background: "#fff", borderBottom: "1px solid #e2e8f0", flexWrap: "wrap" }}>
        <div>
          <strong style={{ fontSize: 15, color: "#0f172a" }}>NHP Product Assistant</strong>
          {latestTurnWithData?.searchData && (
            <span style={{ marginLeft: 10, fontSize: 12, color: "#64748b" }}>
              {latestTurnWithData.searchData.response_time_ms} ms
              {latestTurnWithData.searchData.cache_hit ? " · cached" : ""}
            </span>
          )}
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <button type="button" onClick={() => setShowCompareDrawer((v) => !v)} style={chipButtonStyle}>
            {showCompareDrawer ? "Hide Compare Bar" : "Compare SKUs"}
          </button>
          <button
            type="button"
            disabled={!latestTurnWithData && !latestCompareState}
            onClick={() =>
              openPdfPrintWindow({
                title: "NHP Product Search & Comparison Report",
                apiBaseUrl,
                searchData: latestTurnWithData?.searchData ?? null,
                compareState: latestCompareState ?? null,
              })
            }
            style={{
              ...chipButtonStyle,
              opacity: !latestTurnWithData && !latestCompareState ? 0.5 : 1,
            }}
          >
            Export Full PDF
          </button>
          {turns.length > 0 && (
            <button type="button" onClick={() => setTurns([])} style={chipButtonStyle}>
              Clear Chat
            </button>
          )}
        </div>
      </div>

      {/* Optional Compare Drawer */}
      {showCompareDrawer && (
        <div style={{ display: "flex", gap: 8, alignItems: "center", padding: "10px 16px", background: "#f1f5f9", borderBottom: "1px solid #e2e8f0", flexWrap: "wrap" }}>
          <span style={{ fontSize: 12, fontWeight: 600, color: "#334155" }}>Compare Two Models:</span>
          <input value={skuA} onChange={(e) => setSkuA(e.target.value)} placeholder="SKU A" style={{ ...controlInputStyle, width: 150, height: 32 }} />
          <input value={skuB} onChange={(e) => setSkuB(e.target.value)} placeholder="SKU B" style={{ ...controlInputStyle, width: 150, height: 32 }} />
          <button
            type="button"
            disabled={loading}
            onClick={() => runCompare(skuA.trim().toUpperCase(), skuB.trim().toUpperCase())}
            style={{ ...chipButtonStyle, height: 32, background: "#0f172a", color: "#fff", borderColor: "#0f172a" }}
          >
            Compare
          </button>
        </div>
      )}

      {/* Chat Thread */}
      <div style={{ flex: 1, overflowY: "auto", padding: 16, display: "flex", flexDirection: "column", gap: 16 }}>
        {turns.length === 0 && (
          <div style={{ margin: "auto", textAlign: "center", maxWidth: 520, color: "#475569" }}>
            <div style={{ fontSize: 15, fontWeight: 600, color: "#0f172a", marginBottom: 6 }}>
              Ask about specifications, alternatives, tiered pricing, or compare NHP models
            </div>
            <div style={{ fontSize: 12, marginBottom: 12 }}>
              Examples: &ldquo;Find me an NHP contactor rated at 450V with IP56&rdquo; or &ldquo;What is the difference between these two product models? (ISOSO532PG vs ISOC532PG)&rdquo;
            </div>
          </div>
        )}


        {turns.map((turn) => {
          const allResults = turn.searchData?.results ?? [];
          const sortedResults = sortItemsClient(allResults, turn.sortBy);
          const totalPages = Math.max(1, Math.ceil(sortedResults.length / Math.max(1, turn.pageSize)));
          const safePage = Math.min(turn.page, totalPages);
          const pagedResults = sortedResults.slice((safePage - 1) * turn.pageSize, safePage * turn.pageSize);
          const isCompareTurn = Boolean(turn.compareState && turn.compareState.rows.length > 0);
          const showCards = sortedResults.length > 0 && (!isCompareTurn || turn.showRawCards);

          return (
            <div key={turn.id} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {/* User Bubble */}
              <div style={{ alignSelf: "flex-end", maxWidth: "78%", background: "#2563eb", color: "#fff", borderRadius: "14px 14px 4px 14px", padding: "10px 14px", fontSize: 13 }}>
                <div>{turn.query}</div>
                <div style={{ fontSize: 11, opacity: 0.85, marginTop: 4 }}>
                  Top N: {turn.topN} · Sort: {turn.sortBy}
                </div>
              </div>

              {/* Assistant Bubble */}
              <div style={{ alignSelf: "flex-start", width: "100%", maxWidth: 920, background: "#fff", border: "1px solid #e2e8f0", borderRadius: "4px 14px 14px 14px", padding: 14 }}>
                <div style={{ fontSize: 12, color: turn.error ? "#b91c1c" : "#475569", marginBottom: 8 }}>
                  {turn.error || turn.status}
                </div>

                {turn.searchData?.fallback_broad_search && (
                  <div style={{ fontSize: 12, color: "#1d4ed8", marginBottom: 6 }}>
                    Broad fallback search was used because strict metadata filters returned no hits.
                  </div>
                )}
                {turn.searchData?.notice && (
                  <div style={{ fontSize: 12, color: "#9a5b00", marginBottom: 8 }}>
                    {turn.searchData.notice}
                  </div>
                )}

                {isCompareTurn && turn.compareState && (
                  <CompareTableBlock
                    compareState={turn.compareState}
                    apiBaseUrl={apiBaseUrl}
                    onExportPdf={() =>
                      openPdfPrintWindow({
                        title: `Model Comparison — ${turn.compareState!.skuA} vs ${turn.compareState!.skuB}`,
                        apiBaseUrl,
                        searchData: null,
                        compareState: turn.compareState,
                      })
                    }
                    extraAction={
                      sortedResults.length > 0 && (
                        <button
                          type="button"
                          onClick={() => updateTurn(turn.id, (t) => ({ ...t, showRawCards: !t.showRawCards }))}
                          style={chipButtonStyle}
                        >
                          {turn.showRawCards ? "Hide Search Cards" : "Show Search Cards"}
                        </button>
                      )
                    }
                  />
                )}

                {showCards && turn.searchData && (
                  <div style={{ marginTop: isCompareTurn ? 12 : 0 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
                      <strong style={{ fontSize: 13 }}>
                        Results ({sortedResults.length}) — Page {safePage} of {totalPages}
                      </strong>
                      <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                        <select
                          value={turn.sortBy}
                          onChange={(e) => {
                            const nextSort = e.target.value as SortOption;
                            setSortBy(nextSort);
                            updateTurn(turn.id, (t) => ({ ...t, sortBy: nextSort, page: 1 }));
                          }}
                          style={{ ...controlInputStyle, height: 28, fontSize: 12 }}
                        >
                          <option value="match">Best Match</option>
                          <option value="price_asc">Price: Low to High</option>
                          <option value="price_desc">Price: High to Low</option>
                          <option value="sku">SKU (A-Z)</option>
                        </select>
                        <select
                          value={turn.pageSize}
                          onChange={(e) => {
                            const nextSize = Number(e.target.value);
                            updateTurn(turn.id, (t) => ({ ...t, pageSize: nextSize, page: 1 }));
                          }}
                          style={{ ...controlInputStyle, height: 28, fontSize: 12 }}
                        >
                          <option value={5}>5 / page</option>
                          <option value={10}>10 / page</option>
                          <option value={20}>20 / page</option>
                        </select>
                        <button
                          type="button"
                          onClick={() =>
                            openPdfPrintWindow({
                              title: `NHP Search Results (Page ${safePage}) — "${turn.query}"`,
                              apiBaseUrl,
                              searchData: { ...turn.searchData!, results: pagedResults },
                              compareState: null,
                            })
                          }
                          style={chipButtonStyle}
                        >
                          Export Page PDF
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            openPdfPrintWindow({
                              title: `NHP Search Results (All ${sortedResults.length}) — "${turn.query}"`,
                              apiBaseUrl,
                              searchData: { ...turn.searchData!, results: sortedResults },
                              compareState: null,
                            })
                          }
                          style={chipButtonStyle}
                        >
                          Export All PDF
                        </button>
                      </div>
                    </div>

                    {pagedResults.map((item, idx) => {
                      const href = resolveDatasheetHref(item.datasheet_url, apiBaseUrl, item.sku);
                      const tiers = getPriceTierEntries(item.price_tiers);
                      const key = item.record_key || `${item.sku}-${idx}`;
                      return (
                        <div key={key} style={{ border: "1px solid #e2e8f0", borderRadius: 8, padding: 10, marginBottom: 8 }}>
                          <div style={{ fontSize: 13 }}>
                            <strong>{item.product_name}</strong> —{" "}
                            <span>{item.is_exact_match ? "Exact Match" : "Alternative"}</span>
                            {(item.detected_specs_count ?? 0) > 0 && (
                              <span style={{ fontSize: 11, color: "#64748b", marginLeft: 6 }}>
                                · {item.detected_specs_count} specs
                              </span>
                            )}
                          </div>
                          <div style={{ fontSize: 12, color: "#475569" }}>
                            SKU: {item.sku} | Model: {item.model_number} | Brand: {item.brand}
                          </div>
                          <div style={{ fontSize: 12, margin: "4px 0" }}>{formatSpecs(item.specifications)}</div>
                          {tiers.length > 0 && (
                            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, margin: "4px 0" }}>
                              {tiers.map((t) => (
                                <span key={`${key}-${t.label}`} style={{ fontSize: 11, background: "#eff6ff", border: "1px solid #bfdbfe", color: "#1e3a8a", borderRadius: 4, padding: "1px 6px" }}>
                                  <strong>{t.label}:</strong> {t.value}
                                </span>
                              ))}
                            </div>
                          )}
                          <div style={{ fontSize: 12 }}>{item.match_explanation}</div>
                          {item.differences?.length > 0 && (
                            <ul style={{ margin: "4px 0 0 18px", padding: 0, fontSize: 12, color: "#9a3412" }}>
                              {item.differences.map((d, i) => (
                                <li key={`${key}-d-${i}`}>{d}</li>
                              ))}
                            </ul>
                          )}
                          <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 6, flexWrap: "wrap" }}>
                            <a href={href} target="_blank" rel="noreferrer" style={{ fontSize: 12 }}>
                              Open Datasheet PDF
                            </a>
                            <button
                              type="button"
                              onClick={() => {
                                setSkuA(item.sku);
                                setShowCompareDrawer(true);
                              }}
                              style={chipButtonStyle}
                            >
                              Set as SKU A
                            </button>
                            <button
                              type="button"
                              onClick={() => runCompare(skuA.trim().toUpperCase() || item.sku, item.sku)}
                              style={chipButtonStyle}
                            >
                              Compare vs SKU A
                            </button>
                          </div>
                        </div>
                      );
                    })}

                    {totalPages > 1 && (
                      <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 6 }}>
                        <button
                          type="button"
                          disabled={safePage <= 1}
                          onClick={() => updateTurn(turn.id, (t) => ({ ...t, page: Math.max(1, safePage - 1) }))}
                          style={{ ...chipButtonStyle, opacity: safePage <= 1 ? 0.5 : 1 }}
                        >
                          Prev
                        </button>
                        <span style={{ fontSize: 12 }}>Page {safePage} / {totalPages}</span>
                        <button
                          type="button"
                          disabled={safePage >= totalPages}
                          onClick={() => updateTurn(turn.id, (t) => ({ ...t, page: Math.min(totalPages, safePage + 1) }))}
                          style={{ ...chipButtonStyle, opacity: safePage >= totalPages ? 0.5 : 1 }}
                        >
                          Next
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          );
        })}
        <div ref={threadEndRef} />
      </div>

      {/* Composer */}
      <form onSubmit={handleSend} style={{ padding: "10px 16px", background: "#fff", borderTop: "1px solid #e2e8f0" }}>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Message NHP Assistant (spec search, SKU, or 'What is the difference between ISOSO532PG vs ISOC532PG?')..."
            style={{ ...controlInputStyle, flex: "1 1 300px" }}
          />
          <label style={{ display: "flex", alignItems: "center", gap: 4, fontSize: 12 }}>
            Top N
            <input
              type="number"
              min={1}
              max={100}
              value={topN}
              onChange={(e) => setTopN(Number(e.target.value))}
              style={{ ...controlInputStyle, width: 64, padding: "0 6px" }}
            />
          </label>
          <select
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as SortOption)}
            style={{ ...controlInputStyle, fontSize: 12 }}
          >
            <option value="match">Best Match</option>
            <option value="price_asc">Price ↑</option>
            <option value="price_desc">Price ↓</option>
            <option value="sku">SKU A–Z</option>
          </select>
          <button
            type="submit"
            disabled={loading}
            style={{
              height: 36,
              padding: "0 16px",
              borderRadius: 8,
              border: "1px solid #1d4ed8",
              background: loading ? "#93c5fd" : "#2563eb",
              color: "#fff",
              fontWeight: 600,
              fontSize: 13,
              cursor: loading ? "not-allowed" : "pointer",
            }}
          >
            {loading ? "Running..." : "Send"}
          </button>
        </div>

        <div style={{ display: "flex", gap: 6, alignItems: "center", marginTop: 8, flexWrap: "wrap" }}>
          <span style={{ fontSize: 11, color: "#64748b" }}>Quick Top N:</span>
          {[5, 10, 20, 50].map((preset) => (
            <button
              key={preset}
              type="button"
              onClick={() => setTopN(preset)}
              style={{
                ...chipButtonStyle,
                height: 22,
                padding: "0 8px",
                fontSize: 11,
                borderColor: topN === preset ? "#2563eb" : "#cbd5e1",
                background: topN === preset ? "#eff6ff" : "#fff",
                color: topN === preset ? "#1d4ed8" : "#334155",
              }}
            >
              {preset}
            </button>
          ))}
        </div>
      </form>
    </div>
  );
};
