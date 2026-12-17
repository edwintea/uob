export interface ProductSpecView {
    voltage?: string | null;
    voltage_raw?: string | null;
    voltage_norm?: string | null;
    current_a?: number | null;
    phases?: number | null;
    breaking_ka?: number | null;
    ip_rating?: string | null;
    mounting?: string | null;
}

export interface PriceTierView {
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

export interface SearchResultItemView {
    product_name: string;
    sku: string;
    model_number: string;
    brand?: string;
    supplier?: string;
    specifications?: ProductSpecView;
    price_tiers?: PriceTierView | null;
    datasheet_url?: string | null;
    is_exact_match?: boolean;
    differences?: string[];
    match_explanation?: string;
    distance?: number | null;
}

export interface SearchResponseView {
    query: string;
    response_time_ms?: number;
    exact_match_found?: boolean;
    fallback_broad_search?: boolean;
    notice?: string | null;
    results: SearchResultItemView[];
}

export interface CompareRowView {
    attribute: string;
    model_a: unknown;
    model_b: unknown;
    same: boolean;
}

export interface CompareResponseView {
    sku_a: string;
    sku_b: string;
    comparison: CompareRowView[];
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

function formatSpecSummary(spec?: ProductSpecView): string {
    if (!spec) return "-";
    const voltage = spec.voltage ?? spec.voltage_raw ?? spec.voltage_norm ?? "-";
    const parts = [
        `Voltage: ${voltage}`,
        spec.current_a != null ? `Current: ${spec.current_a}A` : null,
        spec.phases != null ? `Phases: ${spec.phases}` : null,
        spec.breaking_ka != null ? `Breaking: ${spec.breaking_ka}kA` : null,
        spec.ip_rating ? `IP: ${spec.ip_rating}` : null,
        spec.mounting ? `Mounting: ${spec.mounting}` : null,
    ].filter(Boolean);
    return parts.join(" | ");
}

function formatPriceTiersHtml(tiers?: PriceTierView | null): string {
    if (!tiers) return `<span class="muted">-</span>`;

    const entries: string[] = [];
    const newP = formatMoney(tiers.new_price);
    const t3P = formatMoney(tiers.t3_price);
    const t2P = formatMoney(tiers.t2_price);
    const listP = formatMoney(tiers.list_price);
    const lowP = formatMoney(tiers.lowest_price);
    const highP = formatMoney(tiers.highest_price);
    const spreadP = formatMoney(tiers.tier_spread);

    if (newP) entries.push(`<div><strong>New Price:</strong> ${escapeHtml(newP)}</div>`);
    if (t3P) entries.push(`<div><strong>T3:</strong> ${escapeHtml(t3P)}</div>`);
    if (t2P) entries.push(`<div><strong>T2:</strong> ${escapeHtml(t2P)}</div>`);
    if (listP) entries.push(`<div><strong>List Price:</strong> ${escapeHtml(listP)}</div>`);

    if (lowP && highP) {
        entries.push(
            `<div class="muted">Low: ${escapeHtml(tiers.lowest_tier || "Tier")} ${escapeHtml(
                lowP
            )} | High: ${escapeHtml(tiers.highest_tier || "Tier")} ${escapeHtml(highP)}${
                spreadP ? ` | Spread: ${escapeHtml(spreadP)}` : ""
            }</div>`
        );
    }

    return entries.length > 0 ? entries.join("") : `<span class="muted">-</span>`;
}

export function exportProductReportPdf(params: {
    searchData?: SearchResponseView | null;
    compareData?: CompareResponseView | null;
}): void {
    const { searchData, compareData } = params;
    const generatedAt = new Date().toLocaleString();

    const searchSectionHtml = searchData
        ? `
        <section>
            <h2>1. Product Search Results</h2>
            <div class="meta-box">
                <div><strong>Query:</strong> ${escapeHtml(searchData.query)}</div>
                <div><strong>Response Time:</strong> ${escapeHtml(searchData.response_time_ms ?? "-")} ms</div>
                <div><strong>Exact Match Found:</strong> ${searchData.exact_match_found ? "Yes" : "No (Alternatives Shown)"}</div>
                ${searchData.notice ? `<div><strong>Notice:</strong> ${escapeHtml(searchData.notice)}</div>` : ""}
            </div>
            <table>
                <thead>
                    <tr>
                        <th>SKU / Model</th>
                        <th>Product Name</th>
                        <th>Match &amp; Differences</th>
                        <th>Key Specifications</th>
                        <th>Price Tiers</th>
                        <th>Datasheet</th>
                    </tr>
                </thead>
                <tbody>
                    ${searchData.results
                        .map((item) => {
                            const diffs =
                                item.differences && item.differences.length > 0
                                    ? `<ul class="diff-list">${item.differences
                                          .map((d) => `<li>${escapeHtml(d)}</li>`)
                                          .join("")}</ul>`
                                    : `<span class="badge-exact">Exact / No Diffs</span>`;
                            const datasheetHtml = item.datasheet_url
                                ? `<a href="${escapeHtml(item.datasheet_url)}" target="_blank" rel="noreferrer">Datasheet PDF</a>`
                                : "-";
                            return `
                            <tr>
                                <td>
                                    <strong>${escapeHtml(item.sku)}</strong><br/>
                                    <span class="muted">${escapeHtml(item.model_number)}</span>
                                </td>
                                <td>
                                    <strong>${escapeHtml(item.product_name)}</strong><br/>
                                    <span class="muted">${escapeHtml(item.brand || "NHP")}</span>
                                </td>
                                <td>
                                    <div><strong>${item.is_exact_match ? "EXACT MATCH" : "ALTERNATIVE"}</strong></div>
                                    <div class="small">${escapeHtml(item.match_explanation || "")}</div>
                                    ${diffs}
                                </td>
                                <td class="small">${escapeHtml(formatSpecSummary(item.specifications))}</td>
                                <td class="small">${formatPriceTiersHtml(item.price_tiers)}</td>
                                <td class="small">${datasheetHtml}</td>
                            </tr>`;
                        })
                        .join("")}
                </tbody>
            </table>
        </section>`
        : "";

    const compareSectionHtml = compareData
        ? `
        <section>
            <h2>2. Model-to-Model Comparison (${escapeHtml(compareData.sku_a)} vs. ${escapeHtml(compareData.sku_b)})</h2>
            <table>
                <thead>
                    <tr>
                        <th>Attribute</th>
                        <th>Model A (${escapeHtml(compareData.sku_a)})</th>
                        <th>Model B (${escapeHtml(compareData.sku_b)})</th>
                        <th>Status</th>
                    </tr>
                </thead>
                <tbody>
                    ${compareData.comparison
                        .map(
                            (row) => `
                        <tr class="${row.same ? "" : "row-diff"}">
                            <td><strong>${escapeHtml(row.attribute)}</strong></td>
                            <td>${escapeHtml(row.model_a)}</td>
                            <td>${escapeHtml(row.model_b)}</td>
                            <td>${row.same ? "Same" : "Different"}</td>
                        </tr>`
                        )
                        .join("")}
                </tbody>
            </table>
        </section>`
        : "";

    const html = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<title>NHP Product Search &amp; Comparison Report</title>
<style>
    body { font-family: Arial, Helvetica, sans-serif; color: #0f172a; margin: 24px; line-height: 1.45; }
    h1 { font-size: 20px; margin: 0 0 4px; }
    .sub { color: #475569; font-size: 12px; margin-bottom: 18px; }
    h2 { font-size: 15px; margin: 20px 0 8px; border-bottom: 1px solid #cbd5e1; padding-bottom: 4px; }
    .meta-box { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 10px 12px; font-size: 12px; margin-bottom: 12px; }
    table { width: 100%; border-collapse: collapse; font-size: 12px; margin-bottom: 16px; }
    th, td { border: 1px solid #cbd5e1; padding: 7px 8px; text-align: left; vertical-align: top; }
    th { background: #0f172a; color: #ffffff; font-weight: 600; }
    tr:nth-child(even) td { background: #f8fafc; }
    tr.row-diff td { background: #fffbeb; }
    .muted { color: #64748b; font-size: 11px; }
    .small { font-size: 11px; }
    .diff-list { margin: 4px 0 0 16px; padding: 0; font-size: 11px; color: #9a3412; }
    .badge-exact { display: inline-block; background: #dcfce7; color: #166534; padding: 2px 6px; border-radius: 4px; font-size: 11px; font-weight: 600; margin-top: 4px; }
    @media print {
        body { margin: 12px; }
        a { color: #0f172a; text-decoration: none; }
    }
</style>
</head>
<body>
    <h1>NHP Catalogue — Product Search &amp; Specification Comparison Report</h1>
    <div class="sub">Generated: ${escapeHtml(generatedAt)} | Collection: nhp_products (record_kind = NHP_PRODUCT)</div>
    ${searchSectionHtml}
    ${compareSectionHtml}
    <script>
        window.onload = function () {
            window.print();
        };
    </script>
</body>
</html>`;

    const printWin = window.open("", "_blank", "width=960,height=720");
    if (!printWin) {
        alert("Pop-up blocked by browser. Please allow pop-ups to export PDF.");
        return;
    }
    printWin.document.open();
    printWin.document.write(html);
    printWin.document.close();
}
