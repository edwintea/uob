import React, { useState } from "react";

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
  differences: string[];
  match_explanation: string;
}

export interface SearchResponse {
  query: string;
  response_time_ms: number;
  exact_match_found: boolean;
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

function escapeHtml(val: unknown): string {
  return String(val ?? "-")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatMoney(val: number | null | undefined): string | null {
  if (val == null || Number.isNaN(Number(val)) || Number(val) < 0) {
    return null;
  }
  return Number(val).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function formatPriceTiersText(tiers?: PriceTierInfo | null): string {
  if (!tiers) return "-";
  const parts: string[] = [];
  const newP = formatMoney(tiers.new_price);
  const t3P = formatMoney(tiers.t3_price);
  const t2P = formatMoney(tiers.t2_price);
  const listP = formatMoney(tiers.list_price);
  const lowP = formatMoney(tiers.lowest_price);
  const highP = formatMoney(tiers.highest_price);
  const spreadP = formatMoney(tiers.tier_spread);

  if (newP) parts.push(`New Price: ${newP}`);
  if (t3P) parts.push(`T3: ${t3P}`);
  if (t2P) parts.push(`T2: ${t2P}`);
  if (listP) parts.push(`List Price: ${listP}`);

  if (parts.length === 0) return "-";

  let summary = parts.join(" | ");
  if (lowP && highP) {
    summary += ` (Lowest: ${tiers.lowest_tier || "Tier"} ${lowP}, Highest: ${
      tiers.highest_tier || "Tier"
    } ${highP}${spreadP ? `, Spread: ${spreadP}` : ""})`;
  }
  return summary;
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
                    <td class="small">${escapeHtml(formatPriceTiersText(item.price_tiers))}</td>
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
                    <td>${escapeHtml(row.model_a)}</td>
                    <td>${escapeHtml(row.model_b)}</td>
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

export const NhpSearchTab: React.FC<{ apiBaseUrl?: string }> = ({ apiBaseUrl = "" }) => {
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const [searchData, setSearchData] = useState<SearchResponse | null>(null);
  const [skuA, setSkuA] = useState("NHP-MCB-32A-3P-10KA");
  const [skuB, setSkuB] = useState("NHP-MCB-32A-3P-6KA");
  const [compareState, setCompareState] = useState<CompareState | null>(null);
  const [loading, setLoading] = useState(false);

  const handleIngest = async () => {
    setLoading(true);
    setStatus("Ingesting sample products...");
    try {
      const res = await fetch(`${apiBaseUrl}/api/products/ingest`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      if (!res.ok) {
        throw new Error(`Ingest failed (${res.status})`);
      }
      const data = await res.json();
      const recordKind = data.record_kind ?? "NHP_PRODUCT";
      setStatus(
        `Indexed ${data.products_processed ?? data.records_processed ?? 0} NHP products (${
          data.chunks_indexed ?? 0
        } chunks, record_kind=${recordKind}) into ${data.collection}.`
      );
    } catch (err) {
      setStatus(err instanceof Error ? err.message : "Failed to ingest sample products.");
    } finally {
      setLoading(false);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = query.trim();
    if (!trimmed) return;
    setLoading(true);
    setStatus("Searching catalogue...");
    try {
      const res = await fetch(`${apiBaseUrl}/api/products/search`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: trimmed, top_k: 5 }),
      });
      if (!res.ok) {
        throw new Error(`Search failed (${res.status})`);
      }
      const data: SearchResponse = await res.json();
      setSearchData(data);
      setStatus(
        `Response: ${data.response_time_ms} ms | Exact Match: ${data.exact_match_found ? "Yes" : "No"}`
      );
    } catch (err) {
      setStatus(err instanceof Error ? err.message : "Failed to search catalogue.");
    } finally {
      setLoading(false);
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

  const hasSearch = Boolean(searchData && searchData.results.length > 0);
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
        >
          Export Full PDF
        </button>
      </div>

      <form
        onSubmit={handleSearch}
        style={{ display: "flex", gap: 8, marginTop: 12, marginBottom: 12 }}
      >
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="e.g. Find me an NHP contactor rated at 450V with IP56 protection and DIN rail mounting."
          style={{ flex: 1, padding: 8 }}
        />
        <button type="submit" disabled={loading}>
          Search
        </button>
        <button type="button" onClick={handleIngest} disabled={loading}>
          Load Sample
        </button>
      </form>

      {status && <p style={{ fontSize: 13, color: "#444" }}>{status}</p>}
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
            }}
          >
            <strong>Search Results ({searchData.results.length})</strong>
            <button
              type="button"
              disabled={loading}
              onClick={() =>
                openPdfPrintWindow({
                  title: `NHP Search Results — "${searchData.query}"`,
                  apiBaseUrl,
                  searchData,
                  compareState: null,
                })
              }
            >
              Export Search PDF
            </button>
          </div>

          {searchData.results.map((item, itemIdx) => {
            const datasheetHref = resolveDatasheetHref(
              item.datasheet_url,
              apiBaseUrl,
              item.sku
            );
            const tiersText = formatPriceTiersText(item.price_tiers);
            const rowKey = item.record_key || `${item.sku}-${item.model_number}-${itemIdx}`;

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
                <div style={{ fontSize: 13, color: "#555" }}>
                  SKU: {item.sku} | Model: {item.model_number} | Brand: {item.brand}
                </div>
                <div style={{ fontSize: 13, margin: "6px 0" }}>
                  {formatSpecs(item.specifications)}
                </div>
                {tiersText !== "-" && (
                  <div style={{ fontSize: 13, margin: "6px 0", color: "#1e3a8a" }}>
                    <strong>Price Tiers:</strong> {tiersText}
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
          >
            Export Compare PDF
          </button>
        )}
      </div>

      <div style={{ display: "flex", gap: 8, marginBottom: 10 }}>
        <input
          value={skuA}
          onChange={(e) => setSkuA(e.target.value)}
          placeholder="SKU A"
        />
        <input
          value={skuB}
          onChange={(e) => setSkuB(e.target.value)}
          placeholder="SKU B"
        />
        <button type="button" onClick={handleCompare} disabled={loading}>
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
                  {String(row.model_a ?? "-")}
                </td>
                <td style={{ border: "1px solid #ddd", padding: 6 }}>
                  {String(row.model_b ?? "-")}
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
