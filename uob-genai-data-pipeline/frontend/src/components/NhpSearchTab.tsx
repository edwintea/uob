import React, { useMemo, useState } from "react";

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
  price_tiers?: PriceTierInfo | null;
  datasheet_url?: string | null;
  is_exact_match: boolean;
  matched_count?: number;
  differences: string[];
  match_explanation: string;
  distance?: number | null;
}

export type SortOption = "match" | "price_asc" | "price_desc" | "sku";

export interface SearchResponse {
  query: string;
  sort_by?: SortOption;
  top_k?: number;
  response_time_ms: number;
  exact_match_found: boolean;
  fallback_broad_search?: boolean;
  notice?: string | null;
  results: ProductSearchItem[];
}

export interface CompareRow {
  attribute: string;
  model_a: unknown;
  model_b: unknown;
  same: boolean;
}

export interface CompareState {
  skuA: string;
  skuB: string;
  rows: CompareRow[];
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
  height: 38,
  padding: "0 12px",
  boxSizing: "border-box",
  border: "1px solid #cbd5e1",
  borderRadius: 6,
  background: "#fff",
  fontSize: 13,
  color: "#0f172a",
};

const secondaryButtonStyle: React.CSSProperties = {
  height: 32,
  padding: "0 12px",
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
    if (sortBy === "sku") {
      return a.sku.localeCompare(b.sku);
    }
    if (sortBy === "price_asc" || sortBy === "price_desc") {
      const pa = getSortPrice(a);
      const pb = getSortPrice(b);
      if (pa === null && pb === null) return a.sku.localeCompare(b.sku);
      if (pa === null) return 1;
      if (pb === null) return -1;
      return sortBy === "price_asc" ? pa - pb : pb - pa;
    }
    if (a.is_exact_match !== b.is_exact_match) {
      return a.is_exact_match ? -1 : 1;
    }
    const matchDiff = (b.matched_count ?? 0) - (a.matched_count ?? 0);
    if (matchDiff !== 0) return matchDiff;
    const diffCount = a.differences.length - b.differences.length;
    if (diffCount !== 0) return diffCount;
    const da = a.distance ?? 9999;
    const db = b.distance ?? 9999;
    if (da !== db) return da - db;
    return a.sku.localeCompare(b.sku);
  });
  return copy;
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
    if (/^https?:\/\//i.test(rawUrl)) {
      return rawUrl;
    }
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

  const tierMeta: string[] = [];
  if (tiers?.lowest_tier) tierMeta.push(`Lowest: ${escapeHtml(tiers.lowest_tier)}`);
  if (tiers?.highest_tier) tierMeta.push(`Highest: ${escapeHtml(tiers.highest_tier)}`);

  return `
    <div class="tier-list">${badges}</div>
    ${tierMeta.length > 0 ? `<div class="muted">${tierMeta.join(" · ")}</div>` : ""}
  `;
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
          ${
            searchData.fallback_broad_search
              ? `<div><strong>Search Mode:</strong> Broad fallback search</div>`
              : ""
          }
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
                  item.differences && item.differences.length > 0
                    ? `<ul class="diffs">${item.differences.map((d) => `<li>${escapeHtml(d)}</li>`).join("")}</ul>`
                    : "";
                const datasheetHref = resolveDatasheetHref(
                  item.datasheet_url,
                  apiBaseUrl,
                  item.sku
                );
                return `
                  <tr>
                    <td>
                      <strong>${escapeHtml(item.sku)}</strong><br/>
                      <span class="muted">${escapeHtml(item.model_number)}</span>
                    </td>
                    <td>
                      <strong>${escapeHtml(item.product_name)}</strong><br/>
                      <span class="muted">${escapeHtml(item.brand)}</span>
                    </td>
                    <td>
                      <strong>${item.is_exact_match ? "Exact Match" : "Alternative"}</strong>
                      <div class="small">${escapeHtml(item.match_explanation)}</div>
                      ${diffsHtml}
                    </td>
                    <td class="small">${escapeHtml(formatSpecs(item.specifications))}</td>
                    <td class="small">${renderPriceTiersHtml(item.price_tiers)}</td>
                    <td class="small">
                      <a href="${escapeHtml(datasheetHref)}" target="_blank" rel="noreferrer">Open Datasheet PDF</a>
                    </td>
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
            <tr>
              <th>Attribute</th>
              <th>${escapeHtml(compareState.skuA)}</th>
              <th>${escapeHtml(compareState.skuB)}</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            ${compareState.rows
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

  const html = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>${escapeHtml(title)}</title>
  <style>
    body { font-family: Arial, Helvetica, sans-serif; color: #111827; margin: 24px; line-height: 1.45; }
    h1 { font-size: 19px; margin: 0 0 4px; }
    .sub { font-size: 12px; color: #4b5563; margin-bottom: 16px; }
    h2 { font-size: 15px; margin: 20px 0 8px; border-bottom: 1px solid #d1d5db; padding-bottom: 4px; }
    .meta { background: #f9fafb; border: 1px solid #e5e7eb; border-radius: 6px; padding: 10px 12px; font-size: 12px; margin-bottom: 12px; }
    table { width: 100%; border-collapse: collapse; font-size: 12px; margin-bottom: 16px; }
    th, td { border: 1px solid #d1d5db; padding: 7px 8px; text-align: left; vertical-align: top; }
    th { background: #111827; color: #ffffff; }
    tr.diff-row td { background: #fffbeb; }
    .muted { color: #6b7280; font-size: 11px; }
    .small { font-size: 11px; }
    .tier-list { display: flex; flex-wrap: wrap; gap: 4px; margin-bottom: 3px; }
    .tier-chip { background: #eff6ff; border: 1px solid #bfdbfe; color: #1e3a8a; border-radius: 4px; padding: 1px 5px; font-size: 10px; }
    .diffs { margin: 4px 0 0 16px; padding: 0; color: #9a3412; font-size: 11px; }
    @media print {
      body { margin: 12px; }
      a { color: #111827; text-decoration: none; }
    }
  </style>
</head>
<body>
  <h1>${escapeHtml(title)}</h1>
  <div class="sub">Generated: ${escapeHtml(generatedAt)}</div>
  ${searchHtml}
  ${compareHtml}
  <script>
    window.onload = function () {
      window.print();
    };
  </script>
</body>
</html>`;

  const win = window.open("", "_blank", "width=960,height=720");
  if (!win) {
    alert("Pop-up was blocked by the browser. Please allow pop-ups to export PDF.");
    return;
  }
  win.document.open();
  win.document.write(html);
  win.document.close();
}

export const NhpSearchTab: React.FC<{ apiBaseUrl?: string; defaultTopN?: number }> = ({
  apiBaseUrl = "",
  defaultTopN = 10,
}) => {
  const [query, setQuery] = useState("");
  const [topN, setTopN] = useState<number>(defaultTopN);
  const [sortBy, setSortBy] = useState<SortOption>("match");
  const [pageSize, setPageSize] = useState<number>(5);
  const [page, setPage] = useState<number>(1);
  const [status, setStatus] = useState("");
  const [searchData, setSearchData] = useState<SearchResponse | null>(null);
  const [skuA, setSkuA] = useState("440FR1215");
  const [skuB, setSkuB] = useState("100E38EJ00 ");
  const [compareState, setCompareState] = useState<CompareState | null>(null);
  const [loading, setLoading] = useState(false);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = query.trim();
    if (!trimmed) return;
    setLoading(true);
    setStatus("Searching catalogue...");
    try {
      const clampedTopN = Math.min(100, Math.max(1, Number(topN) || 10));
      const res = await fetch(`${apiBaseUrl}/api/products/search`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          query: trimmed,
          top_k: clampedTopN,
          top_n: clampedTopN,
          sort_by: sortBy,
        }),
      });
      if (!res.ok) {
        throw new Error(`Search failed (${res.status})`);
      }
      const data: SearchResponse = await res.json();
      setSearchData(data);
      setPage(1);
      setStatus(
        `Fetched ${data.results.length} results in ${data.response_time_ms} ms | Exact Match: ${
          data.exact_match_found ? "Yes" : "No"
        }`
      );
    } catch (err) {
      setStatus(err instanceof Error ? err.message : "Failed to search catalogue.");
    } finally {
      setLoading(false);
    }
  };

  const handleSortChange = (nextSort: SortOption) => {
    setSortBy(nextSort);
    setPage(1);
    if (searchData) {
      setSearchData({
        ...searchData,
        sort_by: nextSort,
        results: sortItemsClient(searchData.results, nextSort),
      });
    }
  };

  const handleCompare = async () => {
    const cleanA = skuA.trim();
    const cleanB = skuB.trim();
    if (!cleanA || !cleanB) return;
    setLoading(true);
    setStatus("Comparing models...");
    try {
      const res = await fetch(`${apiBaseUrl}/api/products/compare`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sku_a: cleanA, sku_b: cleanB }),
      });
      if (!res.ok) {
        throw new Error(`Compare failed (${res.status})`);
      }
      const data = await res.json();
      setCompareState({
        skuA: cleanA,
        skuB: cleanB,
        rows: data.comparison || [],
      });
      setStatus(`Compared ${cleanA} vs. ${cleanB}.`);
    } catch (err) {
      setStatus(err instanceof Error ? err.message : "Failed to compare models.");
    } finally {
      setLoading(false);
    }
  };

  const allResults = searchData?.results ?? [];
  const totalPages = Math.max(1, Math.ceil(allResults.length / Math.max(1, pageSize)));
  const safePage = Math.min(page, totalPages);
  const pagedResults = useMemo(() => {
    const start = (safePage - 1) * pageSize;
    return allResults.slice(start, start + pageSize);
  }, [allResults, safePage, pageSize]);

  const hasSearch = allResults.length > 0;
  const hasCompare = Boolean(compareState && compareState.rows.length > 0);

  return (
    <div style={{ padding: 16 }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 8,
          flexWrap: "wrap",
        }}
      >
        <h3 style={{ margin: 0 }}>NHP Product Search &amp; Datasheet Retrieval</h3>
        <button
          type="button"
          disabled={loading || (!hasSearch && !hasCompare)}
          onClick={() =>
            openPdfPrintWindow({
              title: "NHP Product Search & Comparison Report",
              apiBaseUrl,
              searchData: hasSearch ? searchData : null,
              compareState: hasCompare ? compareState : null,
            })
          }
          style={{
            ...secondaryButtonStyle,
            opacity: loading || (!hasSearch && !hasCompare) ? 0.5 : 1,
            cursor: loading || (!hasSearch && !hasCompare) ? "not-allowed" : "pointer",
          }}
        >
          Export Full PDF
        </button>
      </div>

      <form
        onSubmit={handleSearch}
        style={{
          display: "flex",
          gap: 8,
          marginTop: 12,
          marginBottom: 8,
          flexWrap: "wrap",
          alignItems: "center",
        }}
      >
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="e.g. Find me an NHP contactor rated at 450V with IP56 protection and DIN rail mounting."
          style={{
            ...controlInputStyle,
            flex: "1 1 280px",
            fontSize: 14,
          }}
        />
        <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
          Top N
          <input
            type="number"
            min={1}
            max={100}
            value={topN}
            onChange={(e) => setTopN(Number(e.target.value))}
            style={{
              ...controlInputStyle,
              width: 72,
              padding: "0 8px",
            }}
          />
        </label>
        <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
          Sort
          <select
            value={sortBy}
            onChange={(e) => handleSortChange(e.target.value as SortOption)}
            style={{
              ...controlInputStyle,
              padding: "0 10px",
            }}
          >
            <option value="match">Best Match</option>
            <option value="price_asc">Price: Low to High</option>
            <option value="price_desc">Price: High to Low</option>
            <option value="sku">SKU (A-Z)</option>
          </select>
        </label>
        <button
          type="submit"
          disabled={loading}
          style={{
            height: 38,
            padding: "0 18px",
            boxSizing: "border-box",
            border: "1px solid #1d4ed8",
            borderRadius: 6,
            background: loading ? "#93c5fd" : "#2563eb",
            color: "#fff",
            fontSize: 14,
            fontWeight: 600,
            cursor: loading ? "not-allowed" : "pointer",
            whiteSpace: "nowrap",
            flexShrink: 0,
          }}
        >
          {loading ? "Searching..." : "Search"}
        </button>
      </form>

      <div style={{ display: "flex", gap: 6, alignItems: "center", marginBottom: 12, flexWrap: "wrap" }}>
        <span style={{ fontSize: 12, color: "#6b7280" }}>Quick Top N:</span>
        {[5, 10, 20, 50].map((preset) => (
          <button
            key={preset}
            type="button"
            disabled={loading}
            onClick={() => setTopN(preset)}
            style={{
              height: 26,
              padding: "0 10px",
              boxSizing: "border-box",
              borderRadius: 6,
              border: topN === preset ? "1px solid #2563eb" : "1px solid #cbd5e1",
              background: topN === preset ? "#eff6ff" : "#fff",
              color: topN === preset ? "#1d4ed8" : "#334155",
              fontSize: 12,
              fontWeight: topN === preset ? 700 : 400,
              cursor: loading ? "not-allowed" : "pointer",
            }}
          >
            {preset}
          </button>
        ))}
      </div>

      {status && <p style={{ fontSize: 13, color: "#444" }}>{status}</p>}
      {searchData?.fallback_broad_search && (
        <p style={{ fontSize: 13, color: "#1d4ed8" }}>
          Broad fallback search was used because strict metadata filters returned no hits.
        </p>
      )}
      {searchData?.notice && (
        <p style={{ fontSize: 13, color: "#9a5b00" }}>{searchData.notice}</p>
      )}

      {hasSearch && searchData && (
        <div style={{ marginBottom: 12 }}>
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              marginBottom: 8,
              gap: 8,
              flexWrap: "wrap",
            }}
          >
            <strong>
              Search Results ({allResults.length}) — Page {safePage} of {totalPages}
            </strong>
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
              <label style={{ display: "flex", alignItems: "center", gap: 4, fontSize: 12 }}>
                Per page
                <select
                  value={pageSize}
                  onChange={(e) => {
                    setPageSize(Number(e.target.value));
                    setPage(1);
                  }}
                  style={{ ...controlInputStyle, height: 32, padding: "0 8px", fontSize: 12 }}
                >
                  <option value={5}>5</option>
                  <option value={10}>10</option>
                  <option value={20}>20</option>
                </select>
              </label>
              <button
                type="button"
                disabled={loading}
                onClick={() =>
                  openPdfPrintWindow({
                    title: `NHP Search Results (Page ${safePage}) — "${searchData.query}"`,
                    apiBaseUrl,
                    searchData: { ...searchData, results: pagedResults },
                    compareState: null,
                  })
                }
                style={secondaryButtonStyle}
              >
                Export Page PDF
              </button>
              <button
                type="button"
                disabled={loading}
                onClick={() =>
                  openPdfPrintWindow({
                    title: `NHP Search Results (All ${allResults.length}) — "${searchData.query}"`,
                    apiBaseUrl,
                    searchData,
                    compareState: null,
                  })
                }
                style={secondaryButtonStyle}
              >
                Export All PDF
              </button>
            </div>
          </div>

          {pagedResults.map((item, itemIdx) => {
            const datasheetHref = resolveDatasheetHref(
              item.datasheet_url,
              apiBaseUrl,
              item.sku
            );
            const tierEntries = getPriceTierEntries(item.price_tiers);
            const rowKey = item.record_key || `${item.sku}-${item.model_number}-${itemIdx}`;
            const matchedCount = item.matched_count ?? 0;

            return (
              <div
                key={rowKey}
                style={{
                  border: "1px solid #ddd",
                  borderRadius: 6,
                  padding: 12,
                  marginBottom: 10,
                }}
              >
                <strong>{item.product_name}</strong> —{" "}
                <span>{item.is_exact_match ? "Exact Match" : "Alternative"}</span>
                {item.is_exact_match ? (
                  <span style={{ fontSize: 12, color: "#15803d", marginLeft: 6 }}>
                    (Exact SKU/match{matchedCount > 0 ? `, ${matchedCount} spec match` : ""})
                  </span>
                ) : (
                  matchedCount > 0 && (
                    <span style={{ fontSize: 12, color: "#6b7280", marginLeft: 6 }}>
                      ({matchedCount} spec match)
                    </span>
                  )
                )}
                <div style={{ fontSize: 13, color: "#555" }}>
                  SKU: {item.sku} | Model: {item.model_number} | Brand: {item.brand}
                </div>
                <div style={{ fontSize: 13, margin: "6px 0" }}>
                  {formatSpecs(item.specifications)}
                </div>

                {tierEntries.length > 0 && (
                  <div style={{ margin: "6px 0" }}>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 6, fontSize: 12 }}>
                      {tierEntries.map((entry) => (
                        <span
                          key={`${rowKey}-${entry.label}`}
                          style={{
                            background: "#eff6ff",
                            border: "1px solid #bfdbfe",
                            color: "#1e3a8a",
                            borderRadius: 4,
                            padding: "2px 8px",
                          }}
                        >
                          <strong>{entry.label}:</strong> {entry.value}
                        </span>
                      ))}
                    </div>
                    {(item.price_tiers?.lowest_tier || item.price_tiers?.highest_tier) && (
                      <div style={{ fontSize: 11, color: "#6b7280", marginTop: 3 }}>
                        {item.price_tiers?.lowest_tier
                          ? `Lowest Tier: ${item.price_tiers.lowest_tier}`
                          : ""}
                        {item.price_tiers?.lowest_tier && item.price_tiers?.highest_tier
                          ? " · "
                          : ""}
                        {item.price_tiers?.highest_tier
                          ? `Highest Tier: ${item.price_tiers.highest_tier}`
                          : ""}
                      </div>
                    )}
                  </div>
                )}

                <div>{item.match_explanation}</div>
                {item.differences && item.differences.length > 0 && (
                  <ul
                    style={{
                      margin: "6px 0 0 18px",
                      padding: 0,
                      fontSize: 13,
                      color: "#9a3412",
                    }}
                  >
                    {item.differences.map((diff, idx) => (
                      <li key={`${rowKey}-diff-${idx}`}>{diff}</li>
                    ))}
                  </ul>
                )}
                <div style={{ marginTop: 6 }}>
                  <a href={datasheetHref} target="_blank" rel="noreferrer">
                    Open Datasheet PDF
                  </a>
                </div>
              </div>
            );
          })}

          {totalPages > 1 && (
            <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 8 }}>
              <button
                type="button"
                disabled={safePage <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                style={{
                  ...secondaryButtonStyle,
                  opacity: safePage <= 1 ? 0.5 : 1,
                  cursor: safePage <= 1 ? "not-allowed" : "pointer",
                }}
              >
                Prev
              </button>
              <span style={{ fontSize: 13 }}>
                Page {safePage} / {totalPages}
              </span>
              <button
                type="button"
                disabled={safePage >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                style={{
                  ...secondaryButtonStyle,
                  opacity: safePage >= totalPages ? 0.5 : 1,
                  cursor: safePage >= totalPages ? "not-allowed" : "pointer",
                }}
              >
                Next
              </button>
            </div>
          )}
        </div>
      )}

      <hr style={{ margin: "20px 0" }} />
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: 10,
        }}
      >
        <h4 style={{ margin: 0 }}>Compare Two Models</h4>
        {hasCompare && compareState && (
          <button
            type="button"
            disabled={loading}
            onClick={() =>
              openPdfPrintWindow({
                title: `Model Comparison — ${compareState.skuA} vs ${compareState.skuB}`,
                apiBaseUrl,
                searchData: null,
                compareState,
              })
            }
            style={secondaryButtonStyle}
          >
            Export Compare PDF
          </button>
        )}
      </div>

      <div style={{ display: "flex", gap: 8, marginBottom: 10, flexWrap: "wrap", alignItems: "center" }}>
        <input
          value={skuA}
          onChange={(e) => setSkuA(e.target.value)}
          placeholder="SKU A"
          style={{ ...controlInputStyle, width: 180 }}
        />
        <input
          value={skuB}
          onChange={(e) => setSkuB(e.target.value)}
          placeholder="SKU B"
          style={{ ...controlInputStyle, width: 180 }}
        />
        <button
          type="button"
          onClick={handleCompare}
          disabled={loading}
          style={{
            height: 38,
            padding: "0 16px",
            boxSizing: "border-box",
            border: "1px solid #0f172a",
            borderRadius: 6,
            background: loading ? "#64748b" : "#0f172a",
            color: "#fff",
            fontSize: 13,
            fontWeight: 600,
            cursor: loading ? "not-allowed" : "pointer",
            whiteSpace: "nowrap",
          }}
        >
          Compare
        </button>
      </div>

      {hasCompare && compareState && (
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <th style={{ border: "1px solid #ddd", padding: 6 }}>Attribute</th>
              <th style={{ border: "1px solid #ddd", padding: 6 }}>{compareState.skuA}</th>
              <th style={{ border: "1px solid #ddd", padding: 6 }}>{compareState.skuB}</th>
              <th style={{ border: "1px solid #ddd", padding: 6 }}>Status</th>
            </tr>
          </thead>
          <tbody>
            {compareState.rows.map((row) => (
              <tr key={row.attribute}>
                <td style={{ border: "1px solid #ddd", padding: 6 }}>{row.attribute}</td>
                <td style={{ border: "1px solid #ddd", padding: 6 }}>
                  {formatCompareValue(row.attribute, row.model_a)}
                </td>
                <td style={{ border: "1px solid #ddd", padding: 6 }}>
                  {formatCompareValue(row.attribute, row.model_b)}
                </td>
                <td style={{ border: "1px solid #ddd", padding: 6 }}>
                  {row.same ? "Same" : "Different"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
};
