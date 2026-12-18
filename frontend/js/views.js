/**
 * Modular HTML renderers for Healthcare Operations Desks & PLAS Vault
 */

import {
  renderAttendanceTrendChart,
  renderHorizontalCountChart,
  renderInventoryMovementChart,
  renderStockHealthChart,
} from "./charts.js";

export function esc(val) {
  return String(val ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

export function fmtTime(iso) {
  if (!iso) return "—";
  return String(iso).replace("T", " ").slice(0, 19);
}

export function fmtMoney(val, masked = false) {
  if (masked || val === null || val === undefined) {
    return `<span class="badge badge-warn">Restricted (Clinical/Admin)</span>`;
  }
  return `₹${Number(val).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
}

export function provenanceBadge(source) {
  if (source === "simulated") return `<span class="badge badge-simulated">SIMULATED</span>`;
  if (source === "sample") return `<span class="badge badge-sample">SAMPLE</span>`;
  return `<span class="badge badge-live">LIVE</span>`;
}

export function priorityBadge(prio) {
  const cls =
    prio === "Critical" || prio === "High"
      ? "badge-danger"
      : prio === "Medium"
      ? "badge-warn"
      : "badge-info";
  return `<span class="badge ${cls}">${esc(prio)}</span>`;
}

export function statusBadge(status) {
  const s = String(status || "");
  if (["Delivered", "Present", "Checked Out", "Completed", "Active", "Closed", "Available"].includes(s)) {
    return `<span class="badge badge-ok">${esc(s)}</span>`;
  }
  if (["Delayed", "Absent", "Missing", "Overdue", "Maintenance"].includes(s)) {
    return `<span class="badge badge-danger">${esc(s)}</span>`;
  }
  if (["Late", "Pending", "Follow-up Needed", "On Leave", "Enquiry", "Dispatched", "On Scene", "En Route to Hospital", "Cold-Chain Transit"].includes(s)) {
    return `<span class="badge badge-warn">${esc(s)}</span>`;
  }
  return `<span class="badge badge-info">${esc(s)}</span>`;
}

const PERM_SETS = {
  admin: new Set([
    "overview:view", "business:view", "business:edit", "users:view", "users:manage", "plas:admin", "data:reset",
    "inventory:view", "inventory:create", "inventory:update", "inventory:delete", "inventory:transact",
    "customers:view", "customers:create", "customers:update", "customers:delete", "customers:interact", "customers:sensitive",
    "employees:view", "employees:create", "employees:checkin", "employees:correct_attendance", "employees:audit_view",
    "orders:view", "orders:create", "orders:update", "orders:sensitive",
    "ambulances:view", "ambulances:create", "ambulances:update",
    "alerts:manage", "activity:view", "analytics:view", "reports:view", "reports:export", "reports:export_sensitive",
  ]),
  nurse: new Set([
    "customers:view", "customers:create", "customers:update", "customers:interact", "customers:sensitive", "alerts:manage",
  ]),
  pharmacy: new Set([
    "inventory:view", "inventory:create", "inventory:update", "inventory:transact", "alerts:manage",
  ]),
  transport: new Set([
    "ambulances:view", "ambulances:create", "ambulances:update",
    "orders:view", "orders:create", "orders:update", "orders:sensitive", "alerts:manage",
  ]),
};

export function can(role, perm) {
  return Boolean(PERM_SETS[role]?.has(perm));
}

function renderScopedAlertsBanner(alerts, title) {
  const active = (alerts || []).filter((a) => a.status !== "resolved");
  if (!active.length) return "";
  return `
    <div class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">${esc(title)}</h2>
          <div class="panel-sub">${active.length} active operational notice(s) in your desk scope</div>
        </div>
      </div>
      <div class="panel-body">
        <div class="alert-list">
          ${active
            .map(
              (a) => `
            <div class="alert-card ${esc(a.priority)}">
              <div>
                <div class="alert-title">${priorityBadge(a.priority)} <span>${esc(a.title)}</span></div>
                <div class="alert-msg">${esc(a.message)}</div>
                <div class="alert-sug">${esc(a.suggestion)}</div>
              </div>
              <div class="alert-actions">
                ${
                  a.status === "active"
                    ? `<button class="btn btn-primary btn-xs" data-action="ack-alert" data-id="${esc(a.alert_id)}">Acknowledge</button>`
                    : `<span class="badge badge-info">ACKNOWLEDGED</span>`
                }
              </div>
            </div>`
            )
            .join("")}
        </div>
      </div>
    </div>
  `;
}

export function renderOverview(state) {
  const { analytics, alerts, activity, business, activeUser, customers, products, ambulances, orders, attendanceData } = state;
  const k = analytics.kpis || {};
  const mods = new Set(business.enabled_modules || []);
  const showResolved = state.ui.showResolvedAlerts;
  const visibleAlerts = alerts.filter((a) => showResolved || a.status !== "resolved");
  const activeCount = alerts.filter((a) => a.status === "active").length;
  const attRecs = attendanceData?.records || [];

  return `
    ${
      activeUser.must_rotate
        ? `<div class="rbac-banner">
            <span><strong>PLAS Security Notice:</strong> Your desk password was rotated by Admin Desk. Please update your personal password in the PLAS Vault.</span>
            <button class="btn btn-primary btn-xs" id="banner-open-plas">Update PLAS Password</button>
          </div>`
        : ""
    }
    <div class="quick-actions">
      ${mods.has("customers") ? `<button class="btn btn-primary btn-sm" data-action="open-customer-modal">+ Add Patient</button>` : ""}
      ${mods.has("customers") ? `<button class="btn btn-outline btn-sm" data-action="open-interaction-modal">+ Log Patient Note</button>` : ""}
      ${mods.has("inventory") ? `<button class="btn btn-primary btn-sm" data-action="open-tx-modal">+ Medicine Stock Move</button>` : ""}
      ${mods.has("inventory") ? `<button class="btn btn-outline btn-sm" data-action="open-scanner">Scan Med Barcode / QR</button>` : ""}
      ${mods.has("supply_chain") ? `<button class="btn btn-outline btn-sm" data-action="open-ambulance-modal">+ Add Ambulance</button>` : ""}
      ${mods.has("supply_chain") ? `<button class="btn btn-outline btn-sm" data-action="open-order-modal">+ Med Transport Dispatch</button>` : ""}
      ${mods.has("employees") ? `<button class="btn btn-outline btn-sm" data-action="open-checkin-modal">+ Staff Shift Check-In</button>` : ""}
    </div>

    <div class="kpi-grid">
      ${mods.has("inventory") ? `
        <div class="kpi-card ${k.low_stock_count > 0 ? "danger" : "ok"}">
          <div class="kpi-label">Medicine &amp; Pharmacy Stock</div>
          <div class="kpi-value">${k.total_units ?? 0} units</div>
          <div class="kpi-sub">${k.total_skus ?? 0} SKUs · <strong>${k.low_stock_count ?? 0}</strong> low stock · ${k.predictive_risk_count ?? 0} burn watch</div>
        </div>` : ""}
      <div class="kpi-card ${activeCount > 0 ? "warn" : "ok"}">
        <div class="kpi-label">Hospital Alerts</div>
        <div class="kpi-value">${activeCount}</div>
        <div class="kpi-sub">Deduplicated active signals (${alerts.filter((a) => a.status === "resolved").length} auto-resolved)</div>
      </div>
      ${mods.has("customers") ? `
        <div class="kpi-card ${k.overdue_followups > 0 ? "warn" : ""}">
          <div class="kpi-label">Patient Care Follow-Ups</div>
          <div class="kpi-value">${k.pending_followups ?? 0}</div>
          <div class="kpi-sub">${k.total_customers ?? 0} patients · <strong>${k.overdue_followups ?? 0}</strong> overdue reminders</div>
        </div>` : ""}
      ${mods.has("employees") ? `
        <div class="kpi-card ${k.missing_today > 0 ? "warn" : "ok"}">
          <div class="kpi-label">Staff Shift Attendance</div>
          <div class="kpi-value">${k.present_today ?? 0}/${k.total_employees ?? 0}</div>
          <div class="kpi-sub">${k.late_today ?? 0} late · ${k.absent_today ?? 0} absent · <strong>${k.missing_today ?? 0}</strong> missing</div>
        </div>` : ""}
      ${mods.has("supply_chain") ? `
        <div class="kpi-card ${k.delayed_orders > 0 ? "danger" : "ok"}">
          <div class="kpi-label">Ambulance &amp; Med Transport</div>
          <div class="kpi-value">${(ambulances || []).length} / ${k.total_orders ?? 0}</div>
          <div class="kpi-sub">Ambulances / Dispatches · <strong>${k.delayed_orders ?? 0}</strong> delayed</div>
        </div>` : ""}
    </div>

    <!-- All-Desk Unified Live Access Grid for Admin -->
    <div class="grid-2">
      ${mods.has("customers") ? `
      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">Nurse Desk Access · Patient Details</h2>
            <div class="panel-sub">${(customers || []).length} patient records · direct care control</div>
          </div>
          <div class="filter-group">
            <button class="btn btn-outline btn-xs" data-action="open-customer-modal">+ Patient</button>
            <button class="btn btn-primary btn-xs" data-action="goto-view" data-target="customers">Open Nurse View</button>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Patient</th><th>Care Program</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>
              ${(customers || []).slice(0, 4).map((c) => `
                <tr>
                  <td><strong>${esc(c.name)}</strong></td>
                  <td>${esc(c.company)}</td>
                  <td>${statusBadge(c.status)}</td>
                  <td>
                    <button class="btn btn-outline btn-xs" data-action="log-cust-note" data-id="${esc(c.customer_id)}">+ Note</button>
                    <button class="btn btn-ghost btn-xs" data-action="edit-customer" data-id="${esc(c.customer_id)}">Edit</button>
                  </td>
                </tr>`).join("") || `<tr><td colspan="4" class="empty-state">No patient records.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>` : ""}

      ${mods.has("inventory") ? `
      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">Pharmacy Desk Access · Medicine Details</h2>
            <div class="panel-sub">${(products || []).length} medicines · direct dispensary control</div>
          </div>
          <div class="filter-group">
            <button class="btn btn-outline btn-xs" data-action="open-product-modal">+ Medicine</button>
            <button class="btn btn-primary btn-xs" data-action="goto-view" data-target="inventory">Open Pharmacy View</button>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>SKU &amp; Medicine</th><th>Qty / Min</th><th>Action</th></tr></thead>
            <tbody>
              ${(products || []).slice(0, 4).map((p) => `
                <tr class="${p.quantity < p.reorder_level ? "row-alert" : ""}">
                  <td><strong>${esc(p.sku)}</strong><br/><span class="panel-sub">${esc(p.name)}</span></td>
                  <td><strong style="color:${p.quantity < p.reorder_level ? "var(--rose)" : "inherit"}">${p.quantity}</strong> / ${p.reorder_level}</td>
                  <td>
                    <button class="btn btn-success btn-xs" data-action="quick-tx" data-type="stock_in" data-id="${esc(p.product_id)}">+ In</button>
                    <button class="btn btn-primary btn-xs" data-action="quick-tx" data-type="stock_out" data-id="${esc(p.product_id)}">- Out</button>
                  </td>
                </tr>`).join("") || `<tr><td colspan="3" class="empty-state">No medicines.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>` : ""}

      ${mods.has("supply_chain") ? `
      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">Transport Desk Access · Ambulances &amp; Med Dispatch</h2>
            <div class="panel-sub">${(ambulances || []).length} ambulances · ${(orders || []).length} medicine dispatches</div>
          </div>
          <div class="filter-group">
            <button class="btn btn-outline btn-xs" data-action="open-ambulance-modal">+ Ambulance</button>
            <button class="btn btn-primary btn-xs" data-action="goto-view" data-target="supply_chain">Open Transport View</button>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Unit / Order</th><th>Route / Cargo</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>
              ${(ambulances || []).slice(0, 2).map((a) => `
                <tr>
                  <td><strong>${esc(a.unit_code)}</strong><br/><span class="panel-sub">${esc(a.vehicle_number)}</span></td>
                  <td>${esc(a.current_location)} &rarr; ${esc(a.destination || "Standby")}</td>
                  <td>${statusBadge(a.status)}</td>
                  <td><button class="btn btn-outline btn-xs" data-action="edit-ambulance" data-id="${esc(a.ambulance_id)}">Route</button></td>
                </tr>`).join("")}
              ${(orders || []).slice(0, 2).map((o) => `
                <tr class="${o.is_delayed ? "row-alert" : ""}">
                  <td><strong>${esc(o.order_id)}</strong><br/><span class="panel-sub">${esc(o.supplier_name)}</span></td>
                  <td>${esc(o.item_summary)} (${o.quantity})</td>
                  <td>${o.is_delayed ? `<span class="badge badge-danger">DELAYED</span>` : statusBadge(o.status)}</td>
                  <td><button class="btn btn-primary btn-xs" data-action="edit-order" data-id="${esc(o.order_id)}">Stage</button></td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
      </div>` : ""}

      ${mods.has("employees") ? `
      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">Staff Shift Attendance &amp; Audits</h2>
            <div class="panel-sub">${attRecs.length} active staff · check-in &amp; audit corrections</div>
          </div>
          <div class="filter-group">
            <button class="btn btn-outline btn-xs" data-action="open-employee-modal">+ Staff</button>
            <button class="btn btn-primary btn-xs" data-action="goto-view" data-target="employees">Open Attendance</button>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Staff</th><th>Dept</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>
              ${attRecs.slice(0, 4).map((r) => `
                <tr class="${r.status === "Missing" ? "row-alert" : ""}">
                  <td><strong>${esc(r.emp_code)}</strong> · ${esc(r.name)}</td>
                  <td>${esc(r.department)}</td>
                  <td>${statusBadge(r.status)}</td>
                  <td>
                    <button class="btn btn-success btn-xs" data-action="att-checkin" data-id="${esc(r.employee_id)}">In</button>
                    <button class="btn btn-outline btn-xs" data-action="att-correct" data-id="${esc(r.employee_id)}">Audit</button>
                  </td>
                </tr>`).join("") || `<tr><td colspan="4" class="empty-state">No staff records.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>` : ""}
    </div>

    <div class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Adaptive Operational Insights &amp; Alert Center</h2>
          <div class="panel-sub">Real-time deduplicated signals across medicines, patient follow-ups, staff shifts &amp; cold-chain transport</div>
        </div>
        <label style="display:flex;align-items:center;gap:6px;font-size:12.5px;cursor:pointer;">
          <input type="checkbox" id="toggle-resolved-alerts" ${showResolved ? "checked" : ""} />
          Show resolved history
        </label>
      </div>
      <div class="panel-body">
        ${
          visibleAlerts.length
            ? `<div class="alert-list">
                ${visibleAlerts
                  .map(
                    (a) => `
                  <div class="alert-card ${esc(a.priority)} ${a.status === "resolved" ? "resolved" : ""}">
                    <div>
                      <div class="alert-title">
                        ${priorityBadge(a.priority)}
                        <span>${esc(a.title)}</span>
                        <span class="badge ${a.status === "resolved" ? "badge-ok" : a.status === "acknowledged" ? "badge-info" : "badge-warn"}">${esc(a.status.toUpperCase())}</span>
                      </div>
                      <div class="alert-msg">${esc(a.message)}</div>
                      <div class="alert-sug">Recommended response: ${esc(a.suggestion)}</div>
                    </div>
                    <div class="alert-actions">
                      <button class="btn btn-outline btn-xs" data-action="jump-record" data-record-type="${esc(a.record_type)}">Inspect</button>
                      ${
                        a.status === "active"
                          ? `<button class="btn btn-primary btn-xs" data-action="ack-alert" data-id="${esc(a.alert_id)}">Acknowledge</button>`
                          : ""
                      }
                    </div>
                  </div>`
                  )
                  .join("")}
              </div>`
            : `<div class="empty-state">All monitored healthcare operations are healthy with zero active exceptions.</div>`
        }
      </div>
    </div>

    <div class="grid-2">
      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">Medicine Stock vs. Safety Threshold</h2>
            <div class="panel-sub">Red bars indicate stock below clinical reorder threshold</div>
          </div>
        </div>
        <div class="panel-body">${renderStockHealthChart((analytics.charts || {}).stock_bars)}</div>
      </div>

      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">Live Hospital Activity Feed</h2>
            <div class="panel-sub">Real-time actions attributed across Admin, Nurse, Pharmacy &amp; Transport Desks</div>
          </div>
        </div>
        <div class="panel-body">
          ${
            activity.length
              ? `<div class="activity-list">
                  ${activity
                    .slice(0, 8)
                    .map(
                      (act) => `
                    <div class="activity-item">
                      <div>
                        <div><strong>${esc(act.summary)}</strong></div>
                        <div class="panel-sub">${esc(act.user_name)} (${esc(act.user_role)}) · ${fmtTime(act.timestamp)}</div>
                      </div>
                      ${provenanceBadge(act.data_source)}
                    </div>`
                    )
                    .join("")}
                </div>`
              : `<div class="empty-state">No operational activity recorded yet.</div>`
          }
        </div>
      </div>
    </div>
  `;
}

export function renderInventory(state) {
  const { products, transactions, alerts, activeUser, ui } = state;
  const categories = ["ALL", ...new Set(products.map((p) => p.category))];
  const filtered = products.filter((p) => {
    if (ui.invCategory !== "ALL" && p.category !== ui.invCategory) return false;
    if (ui.invLowOnly && p.quantity >= p.reorder_level) return false;
    if (ui.invSearch) {
      const q = ui.invSearch.toLowerCase();
      if (
        !p.name.toLowerCase().includes(q) &&
        !p.sku.toLowerCase().includes(q) &&
        !p.barcode.toLowerCase().includes(q)
      ) {
        return false;
      }
    }
    return true;
  });

  const canCreate = can(activeUser.role, "inventory:create");
  const canUpdate = can(activeUser.role, "inventory:update");
  const canDelete = can(activeUser.role, "inventory:delete");
  const totalUnits = products.reduce((s, p) => s + Number(p.quantity || 0), 0);
  const lowCount = products.filter((p) => p.quantity < p.reorder_level).length;
  const burnCount = products.filter((p) => p.quantity >= p.reorder_level && p.prediction?.predictive_risk).length;

  return `
    ${
      activeUser.must_rotate
        ? `<div class="rbac-banner"><span><strong>PLAS Security Notice:</strong> Please update your Pharmacy Desk password in PLAS Vault.</span><button class="btn btn-primary btn-xs" id="banner-open-plas">Update Password</button></div>`
        : ""
    }
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">Medicine SKUs</div><div class="kpi-value">${products.length}</div><div class="kpi-sub">Active formulary &amp; supplies</div></div>
      <div class="kpi-card ok"><div class="kpi-label">Total Stock Units</div><div class="kpi-value">${totalUnits}</div><div class="kpi-sub">Available across dispensary</div></div>
      <div class="kpi-card ${lowCount > 0 ? "danger" : "ok"}"><div class="kpi-label">Low-Stock Medicines</div><div class="kpi-value">${lowCount}</div><div class="kpi-sub">Below safety threshold</div></div>
      <div class="kpi-card ${burnCount > 0 ? "warn" : "ok"}"><div class="kpi-label">Predictive Burn Watch</div><div class="kpi-value">${burnCount}</div><div class="kpi-sub">Projected &le; 4 days stock</div></div>
    </div>

    ${renderScopedAlertsBanner(alerts.filter((a) => a.record_type === "product"), "Pharmacy Medicine Alerts")}

    <div class="toolbar">
      <div class="filter-group">
        <input class="input" id="inv-search" placeholder="Search medicine SKU, name, barcode..." value="${esc(ui.invSearch)}" />
        <select class="input" id="inv-category-filter">
          ${categories.map((c) => `<option value="${esc(c)}" ${ui.invCategory === c ? "selected" : ""}>${c === "ALL" ? "All Categories" : esc(c)}</option>`).join("")}
        </select>
        <label style="display:flex;align-items:center;gap:6px;font-size:12.5px;">
          <input type="checkbox" id="inv-low-only" ${ui.invLowOnly ? "checked" : ""} /> Low Stock Only
        </label>
      </div>
      <div class="filter-group">
        <button class="btn btn-outline btn-sm" data-action="open-scanner">Scan Barcode / QR</button>
        ${canCreate ? `<button class="btn btn-primary btn-sm" data-action="open-product-modal">+ Add Medicine</button>` : ""}
      </div>
    </div>

    <div class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Medicine &amp; Pharmacy Stock Details</h2>
          <div class="panel-sub">${filtered.length} medicines shown · Stock dispenses &amp; thresholds sync in real time</div>
        </div>
      </div>
      <div class="table-wrap">
        ${
          filtered.length
            ? `<table>
                <thead>
                  <tr>
                    <th>SKU / Barcode</th>
                    <th>Medicine Name</th>
                    <th>Category &amp; Campus</th>
                    <th>Qty / Threshold</th>
                    <th>Predictive Burn</th>
                    <th>Status</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  ${filtered
                    .map((p) => {
                      const isLow = p.quantity < p.reorder_level;
                      const pred = p.prediction || {};
                      return `
                      <tr class="${isLow ? "row-alert" : ""}">
                        <td><strong>${esc(p.sku)}</strong><br/><span class="panel-sub">${esc(p.barcode)}</span></td>
                        <td>
                          <strong>${esc(p.name)}</strong> ${provenanceBadge(p.data_source)}<br/>
                          <span class="panel-sub">Unit: ₹${Number(p.unit_price).toLocaleString("en-IN")} · Updated ${fmtTime(p.updated_at)}</span>
                        </td>
                        <td>${esc(p.category)}<br/><span class="panel-sub">${esc(p.branch)}</span></td>
                        <td>
                          <strong style="font-size:15px;color:${isLow ? "var(--rose)" : "inherit"}">${p.quantity}</strong>
                          <span class="panel-sub">/ min ${p.reorder_level}</span>
                        </td>
                        <td>
                          ${
                            pred.avg_daily_burn > 0
                              ? `<span>Burn: <strong>${pred.avg_daily_burn}/day</strong></span><br/>
                                 <span class="panel-sub">${pred.days_to_stockout !== null ? `~${pred.days_to_stockout} days left` : ""}</span>`
                              : `<span class="panel-sub">No recent burn</span>`
                          }
                        </td>
                        <td>
                          ${
                            isLow
                              ? `<span class="badge badge-danger">LOW STOCK</span>`
                              : pred.predictive_risk
                              ? `<span class="badge badge-warn">BURN WATCH</span>`
                              : `<span class="badge badge-ok">HEALTHY</span>`
                          }
                        </td>
                        <td>
                          <div style="display:flex;gap:5px;flex-wrap:wrap;">
                            <button class="btn btn-success btn-xs" data-action="quick-tx" data-type="stock_in" data-id="${esc(p.product_id)}">+ In</button>
                            <button class="btn btn-primary btn-xs" data-action="quick-tx" data-type="stock_out" data-id="${esc(p.product_id)}">- Out</button>
                            <button class="btn btn-outline btn-xs" data-action="quick-tx" data-type="adjustment" data-id="${esc(p.product_id)}">Adjust</button>
                            <button class="btn btn-outline btn-xs" data-action="show-qr" data-id="${esc(p.product_id)}">QR</button>
                            ${canUpdate ? `<button class="btn btn-ghost btn-xs" data-action="edit-product" data-id="${esc(p.product_id)}">Edit</button>` : ""}
                            ${canDelete ? `<button class="btn btn-ghost btn-xs" data-action="delete-product" data-id="${esc(p.product_id)}">Del</button>` : ""}
                          </div>
                        </td>
                      </tr>`;
                    })
                    .join("")}
                </tbody>
              </table>`
            : `<div class="empty-state">No medicines match your filters.</div>`
        }
      </div>
    </div>

    <div class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Medicine Dispense &amp; Stock Movement Ledger</h2>
          <div class="panel-sub">Live record of pharmacy intakes, issues &amp; stock adjustments</div>
        </div>
        <select class="input" id="tx-type-filter">
          <option value="ALL" ${ui.txType === "ALL" ? "selected" : ""}>All Movement Types</option>
          <option value="stock_in" ${ui.txType === "stock_in" ? "selected" : ""}>Stock In</option>
          <option value="stock_out" ${ui.txType === "stock_out" ? "selected" : ""}>Stock Out</option>
          <option value="adjustment" ${ui.txType === "adjustment" ? "selected" : ""}>Adjustments</option>
        </select>
      </div>
      <div class="table-wrap">
        ${
          transactions.length
            ? `<table>
                <thead>
                  <tr><th>Time</th><th>Medicine SKU</th><th>Type</th><th>Delta</th><th>Before &rarr; After</th><th>Staff</th><th>Note</th></tr>
                </thead>
                <tbody>
                  ${transactions
                    .filter((t) => ui.txType === "ALL" || t.type === ui.txType)
                    .slice(0, 30)
                    .map(
                      (t) => `
                    <tr>
                      <td>${fmtTime(t.timestamp)} ${provenanceBadge(t.data_source)}</td>
                      <td><strong>${esc(t.sku)}</strong> · ${esc(t.product_name)}</td>
                      <td><span class="badge ${t.type === "stock_in" ? "badge-ok" : t.type === "stock_out" ? "badge-info" : "badge-warn"}">${esc(t.type)}</span></td>
                      <td><strong>${t.type === "stock_out" ? `-${t.quantity}` : t.quantity >= 0 ? `+${t.quantity}` : t.quantity}</strong></td>
                      <td>${t.previous_qty} &rarr; <strong>${t.new_qty}</strong></td>
                      <td>${esc(t.user_name || t.user_id)}</td>
                      <td>${esc(t.note)}</td>
                    </tr>`
                    )
                    .join("")}
                </tbody>
              </table>`
            : `<div class="empty-state">No medicine movements recorded yet.</div>`
        }
      </div>
    </div>
  `;
}

export function renderCustomers(state) {
  const { customers, interactions, alerts, activeUser, ui } = state;
  const canCreate = can(activeUser.role, "customers:create");
  const canDelete = can(activeUser.role, "customers:delete");
  const canInteract = can(activeUser.role, "customers:interact");
  const statuses = ["ALL", "Lead", "Enquiry", "Active", "Follow-up Needed", "Closed"];

  const filtered = customers.filter((c) => {
    if (ui.crmStatus !== "ALL" && c.status !== ui.crmStatus) return false;
    if (ui.crmSearch) {
      const q = ui.crmSearch.toLowerCase();
      if (!c.name.toLowerCase().includes(q) && !c.company.toLowerCase().includes(q)) return false;
    }
    return true;
  });

  const pendingCnt = interactions.filter((i) => i.status === "Pending" || i.status === "Overdue").length;
  const overdueCnt = interactions.filter((i) => i.status === "Overdue").length;
  const activeCareCnt = customers.filter((c) => c.status === "Active" || c.status === "Follow-up Needed").length;

  return `
    ${
      activeUser.must_rotate
        ? `<div class="rbac-banner"><span><strong>PLAS Security Notice:</strong> Please update your Nurse Desk password in PLAS Vault.</span><button class="btn btn-primary btn-xs" id="banner-open-plas">Update Password</button></div>`
        : ""
    }
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">Patient Records</div><div class="kpi-value">${customers.length}</div><div class="kpi-sub">Registered patients &amp; care referrals</div></div>
      <div class="kpi-card ok"><div class="kpi-label">Active / Follow-Up Care</div><div class="kpi-value">${activeCareCnt}</div><div class="kpi-sub">Patients under active ward/outpatient review</div></div>
      <div class="kpi-card"><div class="kpi-label">Pending Follow-Ups</div><div class="kpi-value">${pendingCnt}</div><div class="kpi-sub">Scheduled care check-ins</div></div>
      <div class="kpi-card ${overdueCnt > 0 ? "danger" : "ok"}"><div class="kpi-label">Overdue Patient Checks</div><div class="kpi-value">${overdueCnt}</div><div class="kpi-sub">Requires immediate nurse call/review</div></div>
    </div>

    ${renderScopedAlertsBanner(alerts.filter((a) => a.record_type === "customer"), "Patient Follow-Up Reminders")}

    <div class="toolbar">
      <div class="filter-group">
        <input class="input" id="crm-search" placeholder="Search patient name or care program..." value="${esc(ui.crmSearch)}" />
        <select class="input" id="crm-status-filter">
          ${statuses.map((s) => `<option value="${esc(s)}" ${ui.crmStatus === s ? "selected" : ""}>${s === "ALL" ? "All Patient Statuses" : esc(s)}</option>`).join("")}
        </select>
      </div>
      <div class="filter-group">
        ${canInteract ? `<button class="btn btn-outline btn-sm" data-action="open-interaction-modal">+ Log Patient Note</button>` : ""}
        ${canCreate ? `<button class="btn btn-primary btn-sm" data-action="open-customer-modal">+ Add Patient</button>` : ""}
      </div>
    </div>

    <div class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Patient Details &amp; Care Records</h2>
          <div class="panel-sub">${filtered.length} patient/care record(s)</div>
        </div>
      </div>
      <div class="table-wrap">
        ${
          filtered.length
            ? `<table>
                <thead>
                  <tr><th>Patient Name &amp; Program</th><th>Contact Details</th><th>Campus &amp; Care Segment</th><th>Status</th><th>Est. Care Value</th><th>Actions</th></tr>
                </thead>
                <tbody>
                  ${filtered
                    .map(
                      (c) => `
                    <tr>
                      <td>
                        <strong>${esc(c.name)}</strong> ${provenanceBadge(c.data_source)}<br/>
                        <span class="panel-sub">${esc(c.company)} · ${esc(c.contact)}</span>
                      </td>
                      <td><div>${esc(c.email || "—")}</div><div class="panel-sub">${esc(c.phone || "—")}</div></td>
                      <td>${esc(c.segment)}<br/><span class="panel-sub">${esc(c.branch)}</span></td>
                      <td>${statusBadge(c.status)}</td>
                      <td>${fmtMoney(c.estimated_value, c.sensitive_masked)}</td>
                      <td>
                        <div style="display:flex;gap:5px;flex-wrap:wrap;">
                          ${canInteract ? `<button class="btn btn-primary btn-xs" data-action="log-cust-note" data-id="${esc(c.customer_id)}">+ Note</button>` : ""}
                          ${canCreate ? `<button class="btn btn-outline btn-xs" data-action="edit-customer" data-id="${esc(c.customer_id)}">Status</button>` : ""}
                          ${canDelete ? `<button class="btn btn-ghost btn-xs" data-action="delete-customer" data-id="${esc(c.customer_id)}">Del</button>` : ""}
                        </div>
                      </td>
                    </tr>`
                    )
                    .join("")}
                </tbody>
              </table>`
            : `<div class="empty-state">No patient details match your filters.</div>`
        }
      </div>
    </div>

    <div class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Patient Care Notes &amp; Follow-Up History</h2>
          <div class="panel-sub">Overdue patient checks automatically highlight and alert Nurse Desk</div>
        </div>
      </div>
      <div class="table-wrap">
        ${
          interactions.length
            ? `<table>
                <thead>
                  <tr><th>Patient / Program</th><th>Channel</th><th>Clinical Note</th><th>Follow-Up Date</th><th>Status</th><th>Action</th></tr>
                </thead>
                <tbody>
                  ${interactions
                    .map(
                      (i) => `
                    <tr class="${i.status === "Overdue" ? "row-alert" : ""}">
                      <td><strong>${esc(i.company)}</strong><br/><span class="panel-sub">${esc(i.customer_name)}</span></td>
                      <td>${esc(i.interaction_type)}</td>
                      <td>${esc(i.note)}<br/><span class="panel-sub">By ${esc(i.user_name || i.user_id)} · ${fmtTime(i.timestamp)} ${provenanceBadge(i.data_source)}</span></td>
                      <td><strong>${esc(i.follow_up_date || "—")}</strong></td>
                      <td>${statusBadge(i.status)}</td>
                      <td>
                        ${
                          i.status !== "Completed" && canInteract
                            ? `<button class="btn btn-success btn-xs" data-action="complete-followup" data-id="${esc(i.interaction_id)}">Mark Done</button>`
                            : `<span class="panel-sub">${i.status === "Completed" ? "Closed" : "Read-only"}</span>`
                        }
                      </td>
                    </tr>`
                    )
                    .join("")}
                </tbody>
              </table>`
            : `<div class="empty-state">No patient notes logged yet.</div>`
        }
      </div>
    </div>
  `;
}

export function renderEmployees(state) {
  const { attendanceData, activeUser, ui } = state;
  const summary = attendanceData.summary || { total: 0, present: 0, late: 0, checked_out: 0, absent: 0, missing: 0 };
  const records = attendanceData.records || [];
  const audits = attendanceData.audits || [];
  const depts = ["ALL", ...new Set(records.map((r) => r.department))];
  const canCorrect = can(activeUser.role, "employees:correct_attendance");

  const filtered = records.filter((r) => ui.empDept === "ALL" || r.department === ui.empDept);

  return `
    <div class="toolbar">
      <div class="filter-group">
        <label style="font-size:12.5px;font-weight:600;">Shift Date:
          <input type="date" class="input" id="att-date-picker" value="${esc(ui.attDate)}" />
        </label>
        <select class="input" id="emp-dept-filter">
          ${depts.map((d) => `<option value="${esc(d)}" ${ui.empDept === d ? "selected" : ""}>${d === "ALL" ? "All Departments" : esc(d)}</option>`).join("")}
        </select>
      </div>
      <div class="filter-group">
        <button class="btn btn-primary btn-sm" data-action="open-employee-modal">+ Register Staff</button>
      </div>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card ok"><div class="kpi-label">On Shift / Checked Out</div><div class="kpi-value">${summary.present + summary.checked_out}</div><div class="kpi-sub">Of ${summary.total} active staff</div></div>
      <div class="kpi-card warn"><div class="kpi-label">Late Shift Punches</div><div class="kpi-value">${summary.late}</div><div class="kpi-sub">Past scheduled shift start</div></div>
      <div class="kpi-card"><div class="kpi-label">Absent / On Leave</div><div class="kpi-value">${summary.absent}</div><div class="kpi-sub">Logged absences</div></div>
      <div class="kpi-card ${summary.missing > 0 ? "danger" : "ok"}"><div class="kpi-label">Missing Check-In</div><div class="kpi-value">${summary.missing}</div><div class="kpi-sub">Flagged for verification</div></div>
    </div>

    <div class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Clinical, Pharmacy &amp; Transport Shift Roster (${esc(attendanceData.date || ui.attDate)})</h2>
          <div class="panel-sub">Live shift check-in/out &amp; Admin Desk audited corrections</div>
        </div>
      </div>
      <div class="table-wrap">
        ${
          filtered.length
            ? `<table>
                <thead>
                  <tr><th>Staff ID &amp; Name</th><th>Department &amp; Campus</th><th>Shift Start</th><th>Check-In / Out</th><th>Status</th><th>Actions</th></tr>
                </thead>
                <tbody>
                  ${filtered
                    .map(
                      (r) => `
                    <tr class="${r.status === "Missing" ? "row-alert" : ""}">
                      <td>
                        <strong>${esc(r.emp_code)}</strong> · ${esc(r.name)} ${provenanceBadge(r.data_source)}<br/>
                        <span class="panel-sub">${esc(r.role_title)}</span>
                      </td>
                      <td>${esc(r.department)}<br/><span class="panel-sub">${esc(r.branch)}</span></td>
                      <td>${esc(r.shift_start)}</td>
                      <td>
                        In: <strong>${esc(r.check_in || "—")}</strong> · Out: <strong>${esc(r.check_out || "—")}</strong>
                        ${r.correction_reason ? `<br/><span class="panel-sub">Audit: ${esc(r.correction_reason)}</span>` : ""}
                      </td>
                      <td>${statusBadge(r.status)}</td>
                      <td>
                        <div style="display:flex;gap:5px;flex-wrap:wrap;">
                          <button class="btn btn-success btn-xs" data-action="att-checkin" data-id="${esc(r.employee_id)}">Check In</button>
                          <button class="btn btn-primary btn-xs" data-action="att-checkout" data-id="${esc(r.employee_id)}">Check Out</button>
                          ${canCorrect ? `<button class="btn btn-outline btn-xs" data-action="att-correct" data-id="${esc(r.employee_id)}">Correct (Audit)</button>` : ""}
                        </div>
                      </td>
                    </tr>`
                    )
                    .join("")}
                </tbody>
              </table>`
            : `<div class="empty-state">No staff found for selected department or campus.</div>`
        }
      </div>
    </div>

    <div class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Shift Attendance Audit Trail</h2>
          <div class="panel-sub">Permanent record of Admin Desk attendance edits with mandatory reason</div>
        </div>
      </div>
      <div class="panel-body">
        ${
          audits.length
            ? `<div class="table-wrap">
                <table>
                  <thead><tr><th>Timestamp</th><th>Staff</th><th>Status Change</th><th>Time Change</th><th>Corrected By</th><th>Reason</th></tr></thead>
                  <tbody>
                    ${audits
                      .map(
                        (a) => `
                      <tr>
                        <td>${fmtTime(a.timestamp)}</td>
                        <td><strong>${esc(a.emp_code)}</strong> · ${esc(a.employee_name)}</td>
                        <td>${esc(a.old_status || "Missing")} &rarr; <strong>${esc(a.new_status)}</strong></td>
                        <td>${esc(a.old_check_in || "—")}/${esc(a.old_check_out || "—")} &rarr; ${esc(a.new_check_in || "—")}/${esc(a.new_check_out || "—")}</td>
                        <td>${esc(a.changed_by_name || a.changed_by)}</td>
                        <td>${esc(a.reason)}</td>
                      </tr>`
                      )
                      .join("")}
                  </tbody>
                </table>
              </div>`
            : `<div class="empty-state">No attendance corrections have been recorded.</div>`
        }
      </div>
    </div>
  `;
}

export function renderSupplyChain(state) {
  const { ambulances, orders, alerts, activeUser, ui } = state;
  const stages = ["Placed", "Processing", "Dispatched", "In Transit", "Delivered"];
  const canAmbCreate = can(activeUser.role, "ambulances:create");
  const canAmbUpdate = can(activeUser.role, "ambulances:update");
  const canOrdCreate = can(activeUser.role, "orders:create");
  const canOrdUpdate = can(activeUser.role, "orders:update");

  const ambList = (ambulances || []).filter((a) => {
    if (ui.ambStatus !== "ALL" && a.status !== ui.ambStatus) return false;
    if (ui.ordSearch) {
      const q = ui.ordSearch.toLowerCase();
      const hay = `${a.unit_code} ${a.vehicle_number} ${a.driver_name} ${a.current_location} ${a.destination}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const filteredOrders = orders.filter((o) => {
    if (ui.ordStatus === "Delayed" && !o.is_delayed) return false;
    if (ui.ordStatus !== "ALL" && ui.ordStatus !== "Delayed" && o.status !== ui.ordStatus) return false;
    if (ui.ordSearch) {
      const q = ui.ordSearch.toLowerCase();
      if (
        !o.order_id.toLowerCase().includes(q) &&
        !o.supplier_name.toLowerCase().includes(q) &&
        !o.item_summary.toLowerCase().includes(q)
      ) {
        return false;
      }
    }
    return true;
  });

  const availAmb = (ambulances || []).filter((a) => a.status === "Available").length;
  const activeAmb = (ambulances || []).filter((a) => ["Dispatched", "On Scene", "En Route to Hospital", "Cold-Chain Transit"].includes(a.status)).length;
  const delayedOrd = orders.filter((o) => o.is_delayed).length;

  // Compute carrier scorecard from visible orders directly
  const carrierMap = {};
  for (const o of orders) {
    const k = o.supplier_name;
    if (!carrierMap[k]) carrierMap[k] = { supplier_name: k, total: 0, delivered: 0, delayed: 0 };
    carrierMap[k].total += 1;
    if (o.status === "Delivered") carrierMap[k].delivered += 1;
    if (o.is_delayed) carrierMap[k].delayed += 1;
  }
  const suppliers = Object.values(carrierMap).map((s) => ({
    ...s,
    on_time_rate: s.total ? Math.round(((s.total - s.delayed) / s.total) * 1000) / 10 : 100,
  }));

  return `
    ${
      activeUser.must_rotate
        ? `<div class="rbac-banner"><span><strong>PLAS Security Notice:</strong> Please update your Transport Desk password in PLAS Vault.</span><button class="btn btn-primary btn-xs" id="banner-open-plas">Update Password</button></div>`
        : ""
    }
    <div class="kpi-grid">
      <div class="kpi-card ok"><div class="kpi-label">Available Ambulances</div><div class="kpi-value">${availAmb}</div><div class="kpi-sub">Of ${(ambulances || []).length} total units</div></div>
      <div class="kpi-card warn"><div class="kpi-label">Active Ambulance / Fleet</div><div class="kpi-value">${activeAmb}</div><div class="kpi-sub">On emergency or cold-chain run</div></div>
      <div class="kpi-card"><div class="kpi-label">Medicine Transport Runs</div><div class="kpi-value">${orders.length}</div><div class="kpi-sub">Tracked pharma/cold-chain orders</div></div>
      <div class="kpi-card ${delayedOrd > 0 ? "danger" : "ok"}"><div class="kpi-label">Delayed Med Transports</div><div class="kpi-value">${delayedOrd}</div><div class="kpi-sub">Past expected ETA</div></div>
    </div>

    ${renderScopedAlertsBanner(alerts.filter((a) => a.record_type === "order" || a.record_type === "ambulance"), "Transport & Delayed Dispatch Alerts")}

    <div class="toolbar">
      <div class="filter-group">
        <input class="input" id="ord-search" placeholder="Search ambulance, vehicle, carrier, medicine..." value="${esc(ui.ordSearch)}" />
        <select class="input" id="amb-status-filter">
          <option value="ALL" ${ui.ambStatus === "ALL" ? "selected" : ""}>All Ambulance Statuses</option>
          <option value="Available" ${ui.ambStatus === "Available" ? "selected" : ""}>Available</option>
          <option value="Dispatched" ${ui.ambStatus === "Dispatched" ? "selected" : ""}>Dispatched</option>
          <option value="On Scene" ${ui.ambStatus === "On Scene" ? "selected" : ""}>On Scene</option>
          <option value="En Route to Hospital" ${ui.ambStatus === "En Route to Hospital" ? "selected" : ""}>En Route to Hospital</option>
          <option value="Cold-Chain Transit" ${ui.ambStatus === "Cold-Chain Transit" ? "selected" : ""}>Cold-Chain Transit</option>
          <option value="Maintenance" ${ui.ambStatus === "Maintenance" ? "selected" : ""}>Maintenance</option>
        </select>
        <select class="input" id="ord-status-filter">
          <option value="ALL" ${ui.ordStatus === "ALL" ? "selected" : ""}>All Medicine Transport Stages</option>
          <option value="Delayed" ${ui.ordStatus === "Delayed" ? "selected" : ""}>Delayed Only</option>
          ${stages.map((s) => `<option value="${s}" ${ui.ordStatus === s ? "selected" : ""}>${s}</option>`).join("")}
        </select>
      </div>
      <div class="filter-group">
        ${canAmbCreate ? `<button class="btn btn-outline btn-sm" data-action="open-ambulance-modal">+ Add Ambulance</button>` : ""}
        ${canOrdCreate ? `<button class="btn btn-primary btn-sm" data-action="open-order-modal">+ New Medicine Transport</button>` : ""}
      </div>
    </div>

    <div class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Ambulance Fleet &amp; Emergency Dispatch Details</h2>
          <div class="panel-sub">${ambList.length} ambulance / cold-chain fleet units</div>
        </div>
      </div>
      <div class="table-wrap">
        ${
          ambList.length
            ? `<table>
                <thead>
                  <tr><th>Unit &amp; Vehicle No.</th><th>Type &amp; Crew</th><th>Route (Current &rarr; Destination)</th><th>Status</th><th>Updated</th><th>Action</th></tr>
                </thead>
                <tbody>
                  ${ambList
                    .map(
                      (a) => `
                    <tr>
                      <td>
                        <strong>${esc(a.unit_code)}</strong> ${provenanceBadge(a.data_source)}<br/>
                        <span class="panel-sub">${esc(a.vehicle_number)} · ${esc(a.branch)}</span>
                      </td>
                      <td>
                        <strong>${esc(a.ambulance_type)}</strong><br/>
                        <span class="panel-sub">Driver: ${esc(a.driver_name)}${a.paramedic_name ? ` · Crew: ${esc(a.paramedic_name)}` : ""}</span>
                      </td>
                      <td>
                        <span>${esc(a.current_location)}</span> &rarr; <strong>${esc(a.destination || "Standby")}</strong>
                      </td>
                      <td>${statusBadge(a.status)}</td>
                      <td>${fmtTime(a.updated_at)}</td>
                      <td>
                        ${canAmbUpdate ? `<button class="btn btn-outline btn-xs" data-action="edit-ambulance" data-id="${esc(a.ambulance_id)}">Update Route</button>` : ""}
                      </td>
                    </tr>`
                    )
                    .join("")}
                </tbody>
              </table>`
            : `<div class="empty-state">No ambulance units match your filters.</div>`
        }
      </div>
    </div>

    <div class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Medicine Transport Dispatches</h2>
          <div class="panel-sub">Cold-chain &amp; pharmacy transport tracking with automatic delay alerts</div>
        </div>
      </div>
      <div class="table-wrap">
        ${
          filteredOrders.length
            ? `<table>
                <thead>
                  <tr><th>Dispatch &amp; Carrier</th><th>Medicine Cargo &amp; Value</th><th>5-Stage Pipeline</th><th>Expected ETA</th><th>Owner &amp; Updated</th><th>Action</th></tr>
                </thead>
                <tbody>
                  ${filteredOrders
                    .map((o) => {
                      const idx = stages.indexOf(o.status);
                      const track = stages
                        .map((st, sIdx) => {
                          let cls = "stage-step";
                          if (o.is_delayed && sIdx === idx) cls += " delayed";
                          else if (sIdx < idx) cls += " done";
                          else if (sIdx === idx) cls += " current";
                          return `<span class="${cls}">${esc(st)}</span>`;
                        })
                        .join("");
                      return `
                      <tr class="${o.is_delayed ? "row-alert" : ""}">
                        <td>
                          <strong>${esc(o.order_id)}</strong> ${o.is_delayed ? `<span class="badge badge-danger">DELAYED</span>` : ""} ${provenanceBadge(o.data_source)}<br/>
                          <span class="panel-sub">${esc(o.supplier_name)} · ${esc(o.branch)}</span>
                        </td>
                        <td>
                          ${esc(o.item_summary)} (<strong>${o.quantity}</strong> units)<br/>
                          <span class="panel-sub">${o.linked_sku ? `Linked: ${esc(o.linked_sku)} · ` : ""}Value: ${fmtMoney(o.order_value, o.sensitive_masked)}</span>
                        </td>
                        <td><div class="stage-track">${track}</div></td>
                        <td><strong>${esc(o.expected_delivery)}</strong></td>
                        <td>${esc(o.responsible_name || o.responsible_user_id)}<br/><span class="panel-sub">${fmtTime(o.updated_at)}</span></td>
                        <td>${canOrdUpdate ? `<button class="btn btn-primary btn-xs" data-action="edit-order" data-id="${esc(o.order_id)}">Update Stage</button>` : ""}</td>
                      </tr>`;
                    })
                    .join("")}
                </tbody>
              </table>`
            : `<div class="empty-state">No medicine transport dispatches match your filters.</div>`
        }
      </div>
    </div>

    <div class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Medicine Transport Carrier SLA Scorecard</h2>
          <div class="panel-sub">On-time cold-chain &amp; medical courier performance</div>
        </div>
      </div>
      <div class="table-wrap">
        ${
          suppliers.length
            ? `<table>
                <thead><tr><th>Carrier / Supplier</th><th>Total Dispatches</th><th>Delivered</th><th>Delayed</th><th>On-Time Rate</th></tr></thead>
                <tbody>
                  ${suppliers
                    .map(
                      (s) => `
                    <tr>
                      <td><strong>${esc(s.supplier_name)}</strong></td>
                      <td>${s.total}</td>
                      <td>${s.delivered}</td>
                      <td><strong style="color:${s.delayed > 0 ? "var(--rose)" : "var(--emerald)"}">${s.delayed}</strong></td>
                      <td><span class="badge ${s.on_time_rate >= 80 ? "badge-ok" : "badge-warn"}">${s.on_time_rate}%</span></td>
                    </tr>`
                    )
                    .join("")}
                </tbody>
              </table>`
            : `<div class="empty-state">No carrier performance data available.</div>`
        }
      </div>
    </div>
  `;
}

export function renderReports(state) {
  const { analytics, products, activeUser, ui } = state;
  const categories = ["ALL", ...new Set(products.map((p) => p.category))];
  const prov = analytics.data_provenance || { sample: 0, live: 0, simulated: 0 };
  const canSensitiveExport = can(activeUser.role, "reports:export_sensitive");

  return `
    <div class="toolbar">
      <div class="filter-group">
        <label style="font-size:12px;font-weight:600;">From: <input type="date" class="input" id="rep-date-from" value="${esc(ui.repDateFrom)}" /></label>
        <label style="font-size:12px;font-weight:600;">To: <input type="date" class="input" id="rep-date-to" value="${esc(ui.repDateTo)}" /></label>
        <select class="input" id="rep-category">
          ${categories.map((c) => `<option value="${esc(c)}" ${ui.repCategory === c ? "selected" : ""}>${c === "ALL" ? "All Categories" : esc(c)}</option>`).join("")}
        </select>
        <button class="btn btn-primary btn-sm" id="apply-rep-filters-btn">Apply BI Filters</button>
      </div>
      <div class="filter-group">
        <button class="btn btn-outline btn-sm" onclick="window.print()">Print / Save PDF Report</button>
      </div>
    </div>

    <div class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Healthcare Data Provenance &amp; Export Center</h2>
          <div class="panel-sub">Last synced: ${fmtTime(analytics.generated_at)} · Distinguishes seeded demo records from live &amp; simulated operations</div>
        </div>
        <div class="filter-group">
          <span class="badge badge-sample">Sample: ${prov.sample}</span>
          <span class="badge badge-live">Live: ${prov.live}</span>
          <span class="badge badge-simulated">Simulated: ${prov.simulated}</span>
        </div>
      </div>
      <div class="panel-body">
        <div class="filter-group">
          <button class="btn btn-outline btn-sm" data-action="export-csv" data-dataset="inventory">Export Medicine Stock CSV</button>
          <button class="btn btn-outline btn-sm" data-action="export-csv" data-dataset="transactions">Export Stock Ledger CSV</button>
          <button class="btn btn-outline btn-sm" data-action="export-csv" data-dataset="customers">${canSensitiveExport ? "" : "&#128274; "}Export Patient CRM CSV</button>
          <button class="btn btn-outline btn-sm" data-action="export-csv" data-dataset="attendance">${canSensitiveExport ? "" : "&#128274; "}Export Staff Shifts CSV</button>
          <button class="btn btn-outline btn-sm" data-action="export-csv" data-dataset="orders">${canSensitiveExport ? "" : "&#128274; "}Export Transport CSV</button>
          <button class="btn btn-outline btn-sm" data-action="export-csv" data-dataset="activity">Export Activity Log CSV</button>
        </div>
      </div>
    </div>

    <div class="grid-2">
      <div class="panel"><div class="panel-header"><h2 class="panel-title">Medicine Stock Movement (In vs Out)</h2></div><div class="panel-body">${renderInventoryMovementChart((analytics.charts || {}).inventory_movement)}</div></div>
      <div class="panel"><div class="panel-header"><h2 class="panel-title">Daily Shift Attendance Trend</h2></div><div class="panel-body">${renderAttendanceTrendChart((analytics.charts || {}).attendance_trend)}</div></div>
      <div class="panel"><div class="panel-header"><h2 class="panel-title">Patient Care Pipeline Breakdown</h2></div><div class="panel-body">${renderHorizontalCountChart((analytics.charts || {}).customer_pipeline, "status", "count", ["#6366f1", "#0ea5e9", "#059669", "#f59e0b", "#64748b"])}</div></div>
      <div class="panel"><div class="panel-header"><h2 class="panel-title">Medicine Transport Stage Distribution</h2></div><div class="panel-body">${renderHorizontalCountChart((analytics.charts || {}).order_stages, "stage", "count", ["#64748b", "#0ea5e9", "#2563eb", "#f59e0b", "#059669"])}</div></div>
    </div>
  `;
}

export function renderSetup(state) {
  const { business, users, plasLogs, activeUser } = state;
  const allModules = [
    { id: "inventory", label: "Medicine & Pharmacy Details" },
    { id: "customers", label: "Patient Details & Care CRM" },
    { id: "employees", label: "Clinical & Ops Attendance" },
    { id: "supply_chain", label: "Ambulance & Medicine Transport" },
  ];
  const enabled = new Set(business.enabled_modules || []);

  return `
    <div class="grid-2">
      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">Healthcare Facility Profile &amp; Modules</h2>
            <div class="panel-sub">Configure healthcare organization, campuses, and active workspace modules</div>
          </div>
        </div>
        <div class="panel-body">
          <form id="business-setup-form">
            <div class="form-grid">
              <div class="form-field full"><label>Organization Name</label><input class="input" name="name" value="${esc(business.name)}" required /></div>
              <div class="form-field"><label>Healthcare Specialty</label><input class="input" name="industry" value="${esc(business.industry)}" required /></div>
              <div class="form-field"><label>Primary Campus</label><input class="input" name="location" value="${esc(business.location)}" required /></div>
              <div class="form-field full"><label>Campuses / Hubs (comma-separated)</label><input class="input" name="branches" value="${esc((business.branches || []).join(", "))}" required /></div>
              <div class="form-field full">
                <label>Enabled Modules</label>
                <div style="display:grid;grid-template-columns:repeat(2,1fr);gap:8px;margin-top:4px;">
                  ${allModules
                    .map(
                      (m) => `
                    <label style="display:flex;align-items:center;gap:6px;font-weight:500;">
                      <input type="checkbox" name="modules" value="${m.id}" ${enabled.has(m.id) ? "checked" : ""} />
                      ${m.label}
                    </label>`
                    )
                    .join("")}
                </div>
              </div>
            </div>
            <div class="form-actions"><button type="submit" class="btn btn-primary btn-sm">Save Healthcare Setup</button></div>
          </form>
        </div>
      </div>

      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">PLAS Desk Accounts &amp; Credential Vault</h2>
            <div class="panel-sub">PBKDF2-HMAC-SHA256 · Lockout protection &amp; Admin password rotation</div>
          </div>
          <div class="filter-group">
            <button class="btn btn-outline btn-xs" id="setup-open-plas-btn">My Password</button>
            <button class="btn btn-primary btn-xs" data-action="open-user-modal">+ Add Desk Account</button>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Desk &amp; User</th><th>Username</th><th>PLAS Status</th><th>Admin Controls</th></tr></thead>
            <tbody>
              ${users
                .map(
                  (u) => `
                <tr>
                  <td>
                    <strong>${esc(u.display_name)}</strong> ${u.user_id === activeUser.user_id ? `<span class="badge badge-info">YOU</span>` : ""}<br/>
                    <span class="panel-sub">${esc(u.desk_label)} · ${esc(u.department)}</span>
                  </td>
                  <td><code>${esc(u.username)}</code></td>
                  <td>
                    ${u.is_locked ? `<span class="badge badge-danger">LOCKED</span>` : `<span class="badge badge-ok">ACTIVE</span>`}
                    ${u.must_rotate ? `<span class="badge badge-warn">ROTATE REQ</span>` : ""}
                    <br/><span class="panel-sub">Updated ${fmtTime(u.password_updated_at)}</span>
                  </td>
                  <td>
                    <div style="display:flex;gap:5px;flex-wrap:wrap;">
                      <button class="btn btn-outline btn-xs" data-action="plas-rotate" data-id="${esc(u.user_id)}">Rotate PW</button>
                      ${u.is_locked ? `<button class="btn btn-success btn-xs" data-action="plas-unlock" data-id="${esc(u.user_id)}">Unlock</button>` : ""}
                    </div>
                  </td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-header">
        <div><h2 class="panel-title">PLAS Security &amp; Login Audit Ledger</h2><div class="panel-sub">All desk sign-ins, failed password attempts, lockouts, and rotations</div></div>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Timestamp</th><th>Event</th><th>Desk Role</th><th>Username</th><th>Detail</th><th>Outcome</th></tr></thead>
          <tbody>
            ${(plasLogs || [])
              .slice(0, 15)
              .map(
                (l) => `
              <tr>
                <td>${fmtTime(l.timestamp)}</td>
                <td><strong>${esc(l.event_type)}</strong></td>
                <td>${esc(l.desk_role)}</td>
                <td><code>${esc(l.username)}</code></td>
                <td>${esc(l.detail)}</td>
                <td>${l.success ? `<span class="badge badge-ok">OK</span>` : `<span class="badge badge-danger">BLOCKED</span>`}</td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>

    <div class="panel">
      <div class="panel-header"><div><h2 class="panel-title">Strict 4-Desk Access &amp; Real-Time Architecture</h2></div></div>
      <div class="panel-body">
        <div class="arch-box">Admin Desk      ──► Full Access (Overview, Medicines, Patients, Staff Attendance, Ambulances, Transport, Reports, Setup &amp; PLAS)
Nurse Desk      ──► Patient Details &amp; Clinical Care Follow-Ups ONLY
Pharmacy Desk   ──► Medicine Details, Dispensary Stock &amp; Barcode Scan ONLY
Transport Desk  ──► Ambulance Fleet Details &amp; Medicine Transport Dispatches ONLY</div>
      </div>
    </div>
  `;
}
