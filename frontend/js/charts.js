/**
 * Zero-dependency SVG charts for OpsPulse BI & Operations Dashboards
 */

function esc(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

export function renderStockHealthChart(stockBars) {
  if (!stockBars || !stockBars.length) {
    return `<div class="empty-state">No inventory data matching current filters.</div>`;
  }
  const items = stockBars.slice(0, 8);
  const maxVal = Math.max(
    10,
    ...items.map((d) => Math.max(d.quantity, d.reorder_level))
  );
  const rowH = 34;
  const height = items.length * rowH + 24;
  const width = 520;
  const labelW = 132;
  const chartW = width - labelW - 55;

  const rows = items
    .map((d, idx) => {
      const y = 10 + idx * rowH;
      const barW = Math.max(2, Math.round((d.quantity / maxVal) * chartW));
      const threshX = labelW + Math.round((d.reorder_level / maxVal) * chartW);
      const fill = d.low ? "#dc2626" : "#1d4ed8";
      return `
        <text x="4" y="${y + 16}" font-size="11.5" font-weight="600" fill="var(--text-main)">${esc(d.sku)}</text>
        <rect x="${labelW}" y="${y + 4}" width="${chartW}" height="18" rx="4" fill="rgba(148, 163, 184, 0.22)" />
        <rect x="${labelW}" y="${y + 4}" width="${barW}" height="18" rx="4" fill="${fill}" />
        <line x1="${threshX}" y1="${y + 1}" x2="${threshX}" y2="${y + 25}" stroke="#f59e0b" stroke-width="2" stroke-dasharray="3,2" />
        <text x="${labelW + chartW + 8}" y="${y + 17}" font-size="11.5" font-weight="700" fill="${d.low ? "var(--rose)" : "var(--text-main)"}">${d.quantity}/${d.reorder_level}</text>
      `;
    })
    .join("");

  return `
    <div class="chart-box">
      <svg viewBox="0 0 ${width} ${height}" width="100%" role="img" aria-label="Stock quantity vs reorder threshold">
        ${rows}
      </svg>
    </div>
    <div class="chart-legend">
      <span><span class="legend-swatch" style="background:#1d4ed8"></span>Healthy Qty</span>
      <span><span class="legend-swatch" style="background:#dc2626"></span>Below Reorder Level</span>
      <span><span class="legend-swatch" style="background:#f59e0b"></span>Reorder Threshold Marker</span>
    </div>
  `;
}

export function renderInventoryMovementChart(series) {
  if (!series || !series.length) {
    return `<div class="empty-state">No inventory transactions in the selected date range.</div>`;
  }
  const items = series.slice(-7);
  const maxVal = Math.max(10, ...items.map((d) => Math.max(d.stock_in || 0, d.stock_out || 0)));
  const width = 520;
  const height = 210;
  const padL = 36;
  const padB = 30;
  const plotH = height - padB - 18;
  const groupW = (width - padL - 16) / items.length;

  const bars = items
    .map((d, i) => {
      const gx = padL + i * groupW + groupW * 0.16;
      const bw = Math.max(10, groupW * 0.28);
      const inH = Math.round(((d.stock_in || 0) / maxVal) * plotH);
      const outH = Math.round(((d.stock_out || 0) / maxVal) * plotH);
      const inY = 14 + plotH - inH;
      const outY = 14 + plotH - outH;
      const shortDate = String(d.date).slice(5);
      return `
        <rect x="${gx}" y="${inY}" width="${bw}" height="${inH}" rx="3" fill="#059669" />
        <text x="${gx + bw / 2}" y="${inY - 4}" text-anchor="middle" font-size="10" fill="#059669" font-weight="700">${d.stock_in || ""}</text>
        <rect x="${gx + bw + 4}" y="${outY}" width="${bw}" height="${outH}" rx="3" fill="#0ea5e9" />
        <text x="${gx + bw + 4 + bw / 2}" y="${outY - 4}" text-anchor="middle" font-size="10" fill="#0284c7" font-weight="700">${d.stock_out || ""}</text>
        <text x="${gx + bw + 2}" y="${height - 8}" text-anchor="middle" font-size="11" fill="var(--text-muted)">${esc(shortDate)}</text>
      `;
    })
    .join("");

  return `
    <div class="chart-box">
      <svg viewBox="0 0 ${width} ${height}" width="100%" role="img" aria-label="Daily stock in and stock out movement">
        <line x1="${padL}" y1="14" x2="${padL}" y2="${14 + plotH}" stroke="var(--border-subtle)" />
        <line x1="${padL}" y1="${14 + plotH}" x2="${width - 10}" y2="${14 + plotH}" stroke="var(--border-subtle)" />
        ${bars}
      </svg>
    </div>
    <div class="chart-legend">
      <span><span class="legend-swatch" style="background:#059669"></span>Stock In</span>
      <span><span class="legend-swatch" style="background:#0ea5e9"></span>Stock Out</span>
    </div>
  `;
}

export function renderAttendanceTrendChart(trend) {
  if (!trend || !trend.length) {
    return `<div class="empty-state">No attendance records in the selected date window.</div>`;
  }
  const items = trend.slice(-7);
  const maxVal = Math.max(1, ...items.map((d) => (d.present || 0) + (d.late || 0) + (d.absent || 0)));
  const width = 520;
  const height = 200;
  const padL = 32;
  const plotH = 146;
  const groupW = (width - padL - 16) / items.length;

  const cols = items
    .map((d, i) => {
      const x = padL + i * groupW + groupW * 0.22;
      const bw = Math.min(34, groupW * 0.56);
      const pH = Math.round(((d.present || 0) / maxVal) * plotH);
      const lH = Math.round(((d.late || 0) / maxVal) * plotH);
      const aH = Math.round(((d.absent || 0) / maxVal) * plotH);
      let curY = 14 + plotH;
      const pY = curY - pH; curY = pY;
      const lY = curY - lH; curY = lY;
      const aY = curY - aH;
      return `
        <rect x="${x}" y="${pY}" width="${bw}" height="${pH}" fill="#059669" />
        <rect x="${x}" y="${lY}" width="${bw}" height="${lH}" fill="#f59e0b" />
        <rect x="${x}" y="${aY}" width="${bw}" height="${aH}" fill="#dc2626" />
        <text x="${x + bw / 2}" y="${height - 10}" text-anchor="middle" font-size="11" fill="var(--text-muted)">${esc(String(d.date).slice(5))}</text>
      `;
    })
    .join("");

  return `
    <div class="chart-box">
      <svg viewBox="0 0 ${width} ${height}" width="100%" role="img" aria-label="Daily attendance trend">
        <line x1="${padL}" y1="14" x2="${padL}" y2="${14 + plotH}" stroke="var(--border-subtle)" />
        <line x1="${padL}" y1="${14 + plotH}" x2="${width - 10}" y2="${14 + plotH}" stroke="var(--border-subtle)" />
        ${cols}
      </svg>
    </div>
    <div class="chart-legend">
      <span><span class="legend-swatch" style="background:#059669"></span>Present / Checked Out</span>
      <span><span class="legend-swatch" style="background:#f59e0b"></span>Late</span>
      <span><span class="legend-swatch" style="background:#dc2626"></span>Absent / Leave</span>
    </div>
  `;
}

export function renderHorizontalCountChart(items, labelKey, countKey, colors) {
  if (!items || !items.length) {
    return `<div class="empty-state">No records available.</div>`;
  }
  const maxVal = Math.max(1, ...items.map((x) => x[countKey] || 0));
  const width = 480;
  const rowH = 34;
  const height = items.length * rowH + 16;
  const labelW = 130;
  const barArea = width - labelW - 50;

  const rows = items
    .map((item, idx) => {
      const y = 8 + idx * rowH;
      const val = item[countKey] || 0;
      const w = Math.max(val > 0 ? 6 : 0, Math.round((val / maxVal) * barArea));
      const color = colors[idx % colors.length];
      return `
        <text x="4" y="${y + 18}" font-size="12" font-weight="600" fill="var(--text-main)">${esc(item[labelKey])}</text>
        <rect x="${labelW}" y="${y + 5}" width="${barArea}" height="18" rx="4" fill="rgba(148, 163, 184, 0.22)" />
        <rect x="${labelW}" y="${y + 5}" width="${w}" height="18" rx="4" fill="${color}" />
        <text x="${labelW + barArea + 10}" y="${y + 18}" font-size="12" font-weight="700" fill="var(--text-main)">${val}</text>
      `;
    })
    .join("");

  return `
    <div class="chart-box">
      <svg viewBox="0 0 ${width} ${height}" width="100%" role="img">
        ${rows}
      </svg>
    </div>
  `;
}
