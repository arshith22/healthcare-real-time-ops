/**
 * Healthcare Application Controller — Strict 4-Desk Isolation, PLAS Auth, Circadian Engine & SSE
 */

import { ApiClient, connectRealtimeStream } from "./api.js";
import { generateBarcodeSvg, generateQrSvg } from "./qr.js";
import {
  can,
  esc,
  fmtTime,
  renderCustomers,
  renderEmployees,
  renderInventory,
  renderOverview,
  renderReports,
  renderSetup,
  renderSupplyChain,
} from "./views.js";

const VIEW_META = {
  overview: { title: "Healthcare Overview", sub: "Full hospital command center across medicines, patients, staff & ambulance fleet" },
  inventory: { title: "Medicine Details", sub: "Pharmacy formulary, medicine stock movements, reorder alerts & barcode/QR dispense" },
  customers: { title: "Patient Details", sub: "Patient profiles, care programs, clinical notes & overdue follow-up reminders" },
  employees: { title: "Staff Attendance", sub: "Shift check-in/out, missing check-in verification & Admin audit trail" },
  supply_chain: { title: "Ambulance & Medicine Transport", sub: "Ambulance fleet dispatch tracking & cold-chain medicine transport pipeline" },
  reports: { title: "Business Intelligence & Reports", sub: "Interactive charts, date/category filters, data provenance & CSV/PDF exports" },
  setup: { title: "Facility Setup & PLAS Vault", sub: "Healthcare campuses, module toggles, 4-desk RBAC & PLAS password management" },
};

const DESK_ALLOWED_VIEWS = {
  admin: ["overview", "inventory", "customers", "employees", "supply_chain", "reports", "setup"],
  nurse: ["customers"],
  pharmacy: ["inventory"],
  transport: ["supply_chain"],
};

const DESK_DEFAULT_VIEW = {
  admin: "overview",
  nurse: "customers",
  pharmacy: "inventory",
  transport: "supply_chain",
};

const CIRCADIAN_INFO = {
  morning: { label: "Morning Dawn (06:00–11:59)", icon: "☀", desc: "High-clarity cool daylight glass" },
  afternoon: { label: "Clinical Daylight (12:00–16:59)", icon: "☼", desc: "Balanced clinical contrast" },
  evening: { label: "Evening Warmth (17:00–20:59)", icon: "🌇", desc: "Low-blue warm amber glass" },
  night: { label: "Night Shift (21:00–05:59)", icon: "☾", desc: "Low-glare nocturnal dark glass" },
};

const DESK_ICONS = { admin: "A", nurse: "N", pharmacy: "P", transport: "T" };

const FALLBACK_DESKS = [
  { role: "admin", title: "Admin Desk", subtitle: "Full Hospital Access: Patients, Medicines, Staff, Ambulances & PLAS", default_username: "admin.ops", badge: "Full Access", demo_hint: "Admin@123" },
  { role: "nurse", title: "Nurse Desk", subtitle: "Patient Details & Clinical Care Follow-Ups Only", default_username: "nurse.ward", badge: "Patients Only", demo_hint: "Nurse@123" },
  { role: "pharmacy", title: "Pharmacy Desk", subtitle: "Medicine Inventory, Stock Movements & Barcode Dispense Only", default_username: "pharmacy.disp", badge: "Medicines Only", demo_hint: "Pharma@123" },
  { role: "transport", title: "Transport Desk", subtitle: "Ambulance Fleet & Medicine Transport Dispatches Only", default_username: "transport.fleet", badge: "Ambulance & Transport", demo_hint: "Trans@123" },
];

const localIsoDate = (dt) => {
  const y = dt.getFullYear();
  const m = String(dt.getMonth() + 1).padStart(2, "0");
  const d = String(dt.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
};
const todayStr = () => localIsoDate(new Date());
const daysAgoStr = (n) => localIsoDate(new Date(Date.now() - n * 86400000));

const state = {
  token: sessionStorage.getItem("healthcare_plas_token") || "",
  circadianPref: localStorage.getItem("healthcare_circadian_pref") || "auto",
  circadianActive: "afternoon",
  selectedDesk: "admin",
  desks: [],
  activeView: "overview",
  activeUser: null,
  users: [],
  plasLogs: [],
  business: { name: "Healthcare Operations Hub", industry: "", location: "", branches: [], enabled_modules: [] },
  alerts: [],
  analytics: { kpis: {}, charts: {}, data_provenance: { sample: 0, live: 0, simulated: 0 } },
  activity: [],
  products: [],
  transactions: [],
  customers: [],
  interactions: [],
  attendanceData: { date: todayStr(), summary: {}, records: [], audits: [] },
  ambulances: [],
  orders: [],
  ui: {
    branch: "ALL",
    showResolvedAlerts: false,
    invSearch: "",
    invCategory: "ALL",
    invLowOnly: false,
    txType: "ALL",
    crmSearch: "",
    crmStatus: "ALL",
    attDate: todayStr(),
    empDept: "ALL",
    ordSearch: "",
    ordStatus: "ALL",
    ambStatus: "ALL",
    repDateFrom: daysAgoStr(6),
    repDateTo: todayStr(),
    repCategory: "ALL",
  },
};

const els = {
  loginPortal: document.getElementById("login-portal"),
  appShell: document.getElementById("app-shell"),
  deskGrid: document.getElementById("desk-grid"),
  loginForm: document.getElementById("plas-login-form"),
  loginDeskSelect: document.getElementById("login-desk-select"),
  loginUsername: document.getElementById("login-username"),
  loginPassword: document.getElementById("login-password"),
  loginError: document.getElementById("login-error-box"),
  selectedDeskTitle: document.getElementById("selected-desk-title"),
  selectedDeskDesc: document.getElementById("selected-desk-desc"),
  loginCircadianSelect: document.getElementById("login-circadian-select"),
  loginCircadianStatus: document.getElementById("login-circadian-status"),
  loginCircadianIcon: document.getElementById("login-circadian-icon"),
  circadianSelect: document.getElementById("circadian-select"),
  circadianIcon: document.getElementById("circadian-icon"),
  circadianCaption: document.getElementById("circadian-phase-caption"),
  main: document.getElementById("main-content"),
  pageTitle: document.getElementById("page-title"),
  pageSub: document.getElementById("page-subtitle"),
  bizName: document.getElementById("biz-name-display"),
  bizMeta: document.getElementById("biz-meta-display"),
  deskLabel: document.getElementById("sidebar-desk-label"),
  userName: document.getElementById("sidebar-user-name"),
  userDept: document.getElementById("sidebar-user-dept"),
  activeDeskBadge: document.getElementById("active-desk-badge"),
  adminDeskTabs: document.getElementById("admin-desk-tabs"),
  demoStripActions: document.getElementById("demo-strip-actions"),
  branchSelect: document.getElementById("global-branch-select"),
  ssePill: document.getElementById("sse-status-pill"),
  sseText: document.getElementById("sse-status-text"),
  lastUpdated: document.getElementById("last-updated-text"),
  provenanceSummary: document.getElementById("provenance-summary"),
  sidebarProv: document.getElementById("sidebar-provenance"),
  navAlertsBadge: document.getElementById("nav-alerts-badge"),
  toastContainer: document.getElementById("toast-container"),
  modalOverlay: document.getElementById("modal-overlay"),
  modalTitle: document.getElementById("modal-title"),
  modalBody: document.getElementById("modal-body"),
  sidebar: document.getElementById("sidebar"),
  sidebarBackdrop: document.getElementById("sidebar-backdrop"),
};

function showToast(message, variant = "info") {
  const div = document.createElement("div");
  div.className = `toast ${variant}`;
  div.textContent = message;
  els.toastContainer.appendChild(div);
  setTimeout(() => div.remove(), 4500);
}

function openModal(title, html) {
  els.modalTitle.textContent = title;
  els.modalBody.innerHTML = html;
  els.modalOverlay.classList.remove("hidden");
}

function closeModal() {
  els.modalOverlay.classList.add("hidden");
  els.modalBody.innerHTML = "";
}

// --- CIRCADIAN DESIGN ENGINE ---

function detectClockCircadianPhase() {
  const hr = new Date().getHours();
  if (hr >= 6 && hr < 12) return "morning";
  if (hr >= 12 && hr < 17) return "afternoon";
  if (hr >= 17 && hr < 21) return "evening";
  return "night";
}

function applyCircadianTheme() {
  const pref = state.circadianPref;
  const active = pref === "auto" ? detectClockCircadianPhase() : pref;
  state.circadianActive = active;
  document.documentElement.setAttribute("data-circadian", active);

  const info = CIRCADIAN_INFO[active] || CIRCADIAN_INFO.afternoon;
  const timeStr = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const statusTxt = `${info.icon} ${info.label} · ${timeStr}`;

  els.circadianSelect.value = pref;
  els.loginCircadianSelect.value = pref;
  els.circadianIcon.textContent = info.icon;
  els.loginCircadianIcon.textContent = info.icon;
  els.loginCircadianStatus.textContent = statusTxt;
  if (els.circadianCaption) {
    els.circadianCaption.textContent = `· ${info.label} (${info.desc})`;
  }
}

setInterval(applyCircadianTheme, 30000);

// --- API CLIENT ---

function handleUnauthorized(msg) {
  state.token = "";
  state.activeUser = null;
  sessionStorage.removeItem("healthcare_plas_token");
  showLoginPortal(msg);
}

const api = new ApiClient(() => state.token, handleUnauthorized);

// --- LOGIN DESKS PORTAL ---

async function showLoginPortal(errorMsg = "") {
  els.appShell.classList.add("hidden");
  els.loginPortal.classList.remove("hidden");
  if (errorMsg) {
    els.loginError.textContent = errorMsg;
    els.loginError.classList.remove("hidden");
  } else {
    els.loginError.classList.add("hidden");
  }

  try {
    const res = await api.get("/api/auth/desks", { skipAuthRedirect: true });
    state.desks = res.desks || FALLBACK_DESKS;
    renderDeskCards();
  } catch (err) {
    state.desks = FALLBACK_DESKS;
    renderDeskCards();
    els.loginError.textContent =
      err.status === 404
        ? "Older server process is still running on this port. Stop it (Ctrl+C) and relaunch start_platform.bat."
        : err.message;
    els.loginError.classList.remove("hidden");
  }
}

function renderDeskCards() {
  els.deskGrid.innerHTML = state.desks
    .map((d) => {
      const selected = d.role === state.selectedDesk ? "selected" : "";
      return `
        <button type="button" class="desk-card ${selected}" data-desk="${esc(d.role)}">
          <div class="desk-card-top">
            <span class="desk-icon">${esc(DESK_ICONS[d.role] || "D")}</span>
            <span class="badge ${d.is_locked ? "badge-danger" : "badge-info"}">${d.is_locked ? "LOCKED" : esc(d.badge)}</span>
          </div>
          <div class="desk-title">${esc(d.title)}</div>
          <div class="desk-sub">${esc(d.subtitle)}</div>
          <div class="desk-user-hint">User: <code>${esc(d.default_username)}</code></div>
        </button>`;
    })
    .join("");

  const activeDesk = state.desks.find((d) => d.role === state.selectedDesk) || state.desks[0];
  if (activeDesk) {
    els.selectedDeskTitle.textContent = `${activeDesk.title} Sign-In`;
    els.selectedDeskDesc.textContent = activeDesk.subtitle;
    els.loginDeskSelect.value = activeDesk.role;
    els.loginUsername.value = activeDesk.default_username;
  }
}

els.deskGrid.addEventListener("click", (e) => {
  const card = e.target.closest("[data-desk]");
  if (!card) return;
  state.selectedDesk = card.getAttribute("data-desk");
  els.loginError.classList.add("hidden");
  els.loginPassword.value = "";
  renderDeskCards();
  els.loginPassword.focus();
});

els.loginDeskSelect.addEventListener("change", (e) => {
  state.selectedDesk = e.target.value;
  els.loginError.classList.add("hidden");
  els.loginPassword.value = "";
  renderDeskCards();
  els.loginPassword.focus();
});

document.getElementById("fill-demo-cred-btn").onclick = () => {
  const activeDesk = state.desks.find((d) => d.role === state.selectedDesk);
  if (activeDesk) {
    els.loginUsername.value = activeDesk.default_username;
    els.loginPassword.value = activeDesk.demo_hint || "";
    els.loginError.classList.add("hidden");
  }
};

document.getElementById("toggle-login-pw").onclick = (e) => {
  const isPw = els.loginPassword.type === "password";
  els.loginPassword.type = isPw ? "text" : "password";
  e.target.textContent = isPw ? "Hide" : "Show";
};

els.loginForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  els.loginError.classList.add("hidden");
  try {
    const res = await api.post(
      "/api/auth/login",
      {
        desk: state.selectedDesk,
        username: els.loginUsername.value.trim(),
        password: els.loginPassword.value,
      },
      { skipAuthRedirect: true }
    );
    state.token = res.token;
    state.activeUser = res.user;
    sessionStorage.setItem("healthcare_plas_token", res.token);
    els.loginPassword.value = "";
    els.loginPortal.classList.add("hidden");
    els.appShell.classList.remove("hidden");
    state.activeView = DESK_DEFAULT_VIEW[res.user.role] || "overview";
    await refreshData();
    showToast(`Signed in to ${res.user.desk_label} as ${res.user.display_name}`, "success");
    if (res.user.must_rotate) openPlasVaultModal();
  } catch (err) {
    els.loginError.textContent =
      err.status === 404
        ? "Older server process is still running on this port. Stop it (Ctrl+C) and relaunch start_platform.bat."
        : err.message;
    els.loginError.classList.remove("hidden");
  }
});

// --- MAIN WORKSPACE ---

function updateTopChrome() {
  if (!state.activeUser) return;
  const role = state.activeUser.role;
  const allowedViews = new Set(DESK_ALLOWED_VIEWS[role] || []);
  const mods = new Set(state.business.enabled_modules || []);

  if (!allowedViews.has(state.activeView)) {
    state.activeView = DESK_DEFAULT_VIEW[role] || "overview";
  }

  const meta = VIEW_META[state.activeView] || VIEW_META.overview;
  els.pageTitle.textContent = meta.title;
  els.pageSub.textContent = meta.sub;
  els.bizName.textContent = state.business.name || "Healthcare";
  els.bizMeta.textContent = `${state.business.location || ""}`;
  els.deskLabel.textContent = state.activeUser.desk_label || `${role} Desk`;
  els.userName.textContent = state.activeUser.display_name;
  els.userDept.textContent = state.activeUser.department;
  els.activeDeskBadge.textContent = (state.activeUser.desk_label || role).toUpperCase();

  // Only Admin sees Simulation & Reset controls and the Master All-Desk Switcher
  els.demoStripActions.classList.toggle("hidden", role !== "admin");
  els.adminDeskTabs.classList.toggle("hidden", role !== "admin");
  if (role === "admin") {
    els.adminDeskTabs.querySelectorAll("[data-admin-view]").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-admin-view") === state.activeView);
    });
  }

  const activeAlerts = state.alerts.filter((a) => a.status === "active").length;
  els.navAlertsBadge.textContent = String(activeAlerts);
  els.navAlertsBadge.classList.toggle("hidden", activeAlerts === 0);

  // Strict per-desk sidebar filtering
  document.querySelectorAll(".nav-item[data-view]").forEach((btn) => {
    const viewName = btn.getAttribute("data-view");
    const modName = btn.getAttribute("data-module");
    const isPermitted = allowedViews.has(viewName) && (!modName || role !== "admin" || mods.has(modName));
    btn.classList.toggle("hidden", !isPermitted);
    btn.classList.toggle("active", viewName === state.activeView);
  });

  const branches = state.business.branches || [];
  const prevBranch = state.ui.branch;
  els.branchSelect.innerHTML =
    `<option value="ALL">All Campuses</option>` +
    branches.map((b) => `<option value="${esc(b)}">${esc(b)}</option>`).join("");
  els.branchSelect.value = branches.includes(prevBranch) || prevBranch === "ALL" ? prevBranch : "ALL";

  const prov = state.analytics.data_provenance || { sample: 0, live: 0, simulated: 0 };
  els.provenanceSummary.innerHTML = `Records: <strong>${prov.sample} Sample</strong> · <strong>${prov.live} Live</strong> · <strong>${prov.simulated} Simulated</strong>`;
  els.sidebarProv.textContent = `${prov.sample} sample · ${prov.live + prov.simulated} live/sim`;
  els.lastUpdated.textContent = new Date().toLocaleTimeString();
}

async function refreshData(silent = false) {
  if (!state.token) return;
  try {
    const bParam = encodeURIComponent(state.ui.branch);
    const boot = await api.get(
      `/api/bootstrap?branch=${bParam}&category=${encodeURIComponent(state.ui.repCategory)}&date_from=${encodeURIComponent(state.ui.repDateFrom)}&date_to=${encodeURIComponent(state.ui.repDateTo)}`
    );
    state.activeUser = boot.active_user;
    state.users = boot.users || [];
    state.business = boot.business;
    state.alerts = boot.alerts || [];
    state.analytics = boot.analytics || { kpis: {}, charts: {}, data_provenance: { sample: 0, live: 0, simulated: 0 } };
    state.activity = boot.activity || [];

    const role = state.activeUser.role;
    const tasks = [];

    if (can(role, "inventory:view")) {
      tasks.push(
        api.get(`/api/products?branch=${bParam}`).then((r) => { state.products = r.products; }),
        api.get(`/api/inventory/transactions?branch=${bParam}`).then((r) => { state.transactions = r.transactions; })
      );
    } else {
      state.products = [];
      state.transactions = [];
    }

    if (can(role, "customers:view")) {
      tasks.push(
        api.get(`/api/customers?branch=${bParam}`).then((r) => {
          state.customers = r.customers;
          state.interactions = r.interactions;
        })
      );
    } else {
      state.customers = [];
      state.interactions = [];
    }

    if (can(role, "employees:view")) {
      tasks.push(
        api.get(`/api/attendance?date=${encodeURIComponent(state.ui.attDate)}&branch=${bParam}`).then((r) => {
          state.attendanceData = r;
        })
      );
    } else {
      state.attendanceData = { date: todayStr(), summary: {}, records: [], audits: [] };
    }

    if (can(role, "ambulances:view")) {
      tasks.push(
        api.get(`/api/ambulances?branch=${bParam}`).then((r) => { state.ambulances = r.ambulances; })
      );
    } else {
      state.ambulances = [];
    }

    if (can(role, "orders:view")) {
      tasks.push(
        api.get(`/api/orders?branch=${bParam}`).then((r) => { state.orders = r.orders; })
      );
    } else {
      state.orders = [];
    }

    if (can(role, "plas:admin")) {
      tasks.push(api.get("/api/plas/logs").then((r) => { state.plasLogs = r.logs; }));
    } else {
      state.plasLogs = [];
    }

    await Promise.all(tasks);

    updateTopChrome();
    renderCurrentView();
  } catch (err) {
    if (err.status === 401) return;
    if (!silent) showToast(err.message, "error");
  }
}

function renderCurrentView() {
  switch (state.activeView) {
    case "overview": els.main.innerHTML = renderOverview(state); break;
    case "inventory": els.main.innerHTML = renderInventory(state); break;
    case "customers": els.main.innerHTML = renderCustomers(state); break;
    case "employees": els.main.innerHTML = renderEmployees(state); break;
    case "supply_chain": els.main.innerHTML = renderSupplyChain(state); break;
    case "reports": els.main.innerHTML = renderReports(state); break;
    case "setup": els.main.innerHTML = renderSetup(state); break;
    default: els.main.innerHTML = renderOverview(state);
  }
  bindViewEvents();
}

function bindViewEvents() {
  document.getElementById("banner-open-plas")?.addEventListener("click", openPlasVaultModal);
  document.getElementById("setup-open-plas-btn")?.addEventListener("click", openPlasVaultModal);

  document.getElementById("toggle-resolved-alerts")?.addEventListener("change", (e) => {
    state.ui.showResolvedAlerts = e.target.checked;
    renderCurrentView();
  });

  document.getElementById("inv-search")?.addEventListener("input", (e) => {
    state.ui.invSearch = e.target.value;
    renderCurrentView();
    const el = document.getElementById("inv-search");
    if (el) { el.focus(); el.setSelectionRange(el.value.length, el.value.length); }
  });
  document.getElementById("inv-category-filter")?.addEventListener("change", (e) => {
    state.ui.invCategory = e.target.value;
    renderCurrentView();
  });
  document.getElementById("inv-low-only")?.addEventListener("change", (e) => {
    state.ui.invLowOnly = e.target.checked;
    renderCurrentView();
  });
  document.getElementById("tx-type-filter")?.addEventListener("change", (e) => {
    state.ui.txType = e.target.value;
    renderCurrentView();
  });

  document.getElementById("crm-search")?.addEventListener("input", (e) => {
    state.ui.crmSearch = e.target.value;
    renderCurrentView();
    const el = document.getElementById("crm-search");
    if (el) { el.focus(); el.setSelectionRange(el.value.length, el.value.length); }
  });
  document.getElementById("crm-status-filter")?.addEventListener("change", (e) => {
    state.ui.crmStatus = e.target.value;
    renderCurrentView();
  });

  document.getElementById("att-date-picker")?.addEventListener("change", async (e) => {
    state.ui.attDate = e.target.value || todayStr();
    await refreshData();
  });
  document.getElementById("emp-dept-filter")?.addEventListener("change", (e) => {
    state.ui.empDept = e.target.value;
    renderCurrentView();
  });

  document.getElementById("ord-search")?.addEventListener("input", (e) => {
    state.ui.ordSearch = e.target.value;
    renderCurrentView();
    const el = document.getElementById("ord-search");
    if (el) { el.focus(); el.setSelectionRange(el.value.length, el.value.length); }
  });
  document.getElementById("amb-status-filter")?.addEventListener("change", (e) => {
    state.ui.ambStatus = e.target.value;
    renderCurrentView();
  });
  document.getElementById("ord-status-filter")?.addEventListener("change", (e) => {
    state.ui.ordStatus = e.target.value;
    renderCurrentView();
  });

  document.getElementById("apply-rep-filters-btn")?.addEventListener("click", async () => {
    state.ui.repDateFrom = document.getElementById("rep-date-from").value;
    state.ui.repDateTo = document.getElementById("rep-date-to").value;
    state.ui.repCategory = document.getElementById("rep-category").value;
    await refreshData();
    showToast("BI filters applied.", "success");
  });

  document.getElementById("business-setup-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const modules = [...e.target.querySelectorAll('input[name="modules"]:checked')].map((x) => x.value);
    const branches = String(fd.get("branches") || "").split(",").map((s) => s.trim()).filter(Boolean);
    try {
      await api.put("/api/business", {
        name: fd.get("name"),
        industry: fd.get("industry"),
        location: fd.get("location"),
        branches,
        enabled_modules: modules,
      });
      showToast("Healthcare organization setup updated.", "success");
      await refreshData();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}

// --- ACTION DELEGATION ---

els.main.addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-action]");
  if (!btn || !state.activeUser) return;
  const action = btn.getAttribute("data-action");
  const id = btn.getAttribute("data-id");
  const role = state.activeUser.role;

  try {
    if (action === "goto-view") {
      state.activeView = btn.getAttribute("data-target");
      updateTopChrome();
      renderCurrentView();
    } else if (action === "jump-record") {
      const map = { product: "inventory", order: "supply_chain", ambulance: "supply_chain", customer: "customers", employee: "employees" };
      state.activeView = map[btn.getAttribute("data-record-type")] || DESK_DEFAULT_VIEW[role] || "overview";
      updateTopChrome();
      renderCurrentView();
    } else if (action === "ack-alert") {
      await api.post(`/api/alerts/${encodeURIComponent(id)}/ack`);
      showToast("Alert acknowledged.", "success");
      await refreshData();
    } else if (action === "open-product-modal") {
      if (!can(role, "inventory:create")) return showToast("Access denied: Pharmacy or Admin Desk required.", "error");
      openProductModal();
    } else if (action === "edit-product") {
      if (!can(role, "inventory:update")) return showToast("Access denied: Pharmacy or Admin Desk required.", "error");
      const prod = state.products.find((p) => p.product_id === id);
      if (prod) openProductModal(prod);
    } else if (action === "delete-product") {
      if (!confirm("Delete this medicine item?")) return;
      await api.del(`/api/products/${encodeURIComponent(id)}`);
      showToast("Medicine item removed.", "success");
      await refreshData();
    } else if (action === "open-tx-modal") {
      openTxModal();
    } else if (action === "quick-tx") {
      openTxModal(id, btn.getAttribute("data-type"));
    } else if (action === "show-qr") {
      const prod = state.products.find((p) => p.product_id === id);
      if (prod) openQrLabelModal(prod);
    } else if (action === "open-scanner") {
      openBarcodeScannerModal();
    } else if (action === "open-customer-modal") {
      if (!can(role, "customers:create")) return showToast("Access denied: Nurse or Admin Desk required.", "error");
      openCustomerModal();
    } else if (action === "edit-customer") {
      if (!can(role, "customers:update")) return showToast("Access denied: Nurse or Admin Desk required.", "error");
      const cust = state.customers.find((c) => c.customer_id === id);
      if (cust) openCustomerModal(cust);
    } else if (action === "delete-customer") {
      if (!confirm("Delete this patient record?")) return;
      await api.del(`/api/customers/${encodeURIComponent(id)}`);
      showToast("Patient record deleted.", "success");
      await refreshData();
    } else if (action === "open-interaction-modal" || action === "log-cust-note") {
      if (!can(role, "customers:interact")) return showToast("Access denied for current desk.", "error");
      openInteractionModal(id);
    } else if (action === "complete-followup") {
      await api.put(`/api/interactions/${encodeURIComponent(id)}`, { status: "Completed" });
      showToast("Patient follow-up marked Completed.", "success");
      await refreshData();
    } else if (action === "open-employee-modal") {
      if (!can(role, "employees:create")) return showToast("Access denied: Admin Desk required.", "error");
      openEmployeeModal();
    } else if (action === "open-checkin-modal") {
      openCheckinModal();
    } else if (action === "att-checkin") {
      await api.post("/api/attendance/checkin", { employee_id: id, date: state.ui.attDate, action: "check_in" });
      showToast("Shift check-in recorded.", "success");
      await refreshData();
    } else if (action === "att-checkout") {
      await api.post("/api/attendance/checkin", { employee_id: id, date: state.ui.attDate, action: "check_out" });
      showToast("Shift check-out recorded.", "success");
      await refreshData();
    } else if (action === "att-correct") {
      if (!can(role, "employees:correct_attendance")) return showToast("Access denied: Admin Desk required.", "error");
      const rec = (state.attendanceData.records || []).find((r) => r.employee_id === id);
      if (rec) openAttendanceCorrectModal(rec);
    } else if (action === "open-ambulance-modal") {
      if (!can(role, "ambulances:create")) return showToast("Access denied: Transport or Admin Desk required.", "error");
      openAmbulanceModal();
    } else if (action === "edit-ambulance") {
      if (!can(role, "ambulances:update")) return showToast("Access denied: Transport or Admin Desk required.", "error");
      const amb = state.ambulances.find((a) => a.ambulance_id === id);
      if (amb) openAmbulanceModal(amb);
    } else if (action === "open-order-modal") {
      if (!can(role, "orders:create")) return showToast("Access denied: Transport or Admin Desk required.", "error");
      openOrderModal();
    } else if (action === "edit-order") {
      if (!can(role, "orders:update")) return showToast("Access denied: Transport or Admin Desk required.", "error");
      const ord = state.orders.find((o) => o.order_id === id);
      if (ord) openOrderModal(ord);
    } else if (action === "export-csv") {
      await api.downloadCsv(btn.getAttribute("data-dataset"));
      showToast("CSV export downloaded.", "success");
    } else if (action === "open-user-modal") {
      if (!can(role, "users:manage")) return showToast("Access denied: Admin Desk required.", "error");
      openUserModal();
    } else if (action === "plas-rotate") {
      if (!can(role, "plas:admin")) return showToast("Access denied: Admin Desk required.", "error");
      const u = state.users.find((x) => x.user_id === id);
      if (u) openPlasRotateModal(u);
    } else if (action === "plas-unlock") {
      const res = await api.post("/api/plas/admin-rotate", { target_user_id: id, unlock_only: true });
      showToast(`Unlocked ${res.user.username}.`, "success");
      await refreshData();
    }
  } catch (err) {
    showToast(err.message, "error");
  }
});

// --- PLAS PASSWORD MANAGEMENT MODALS ---

function calcPwStrength(pw) {
  let score = 0;
  if (pw.length >= 8) score += 20;
  if (/[A-Z]/.test(pw)) score += 20;
  if (/[a-z]/.test(pw)) score += 20;
  if (/\d/.test(pw)) score += 20;
  if (/[^A-Za-z0-9]/.test(pw)) score += 20;
  return score;
}

function openPlasVaultModal() {
  const u = state.activeUser;
  openModal("PLAS — Password & Login Management", `
    <div class="glass-inset" style="padding:12px;margin-bottom:14px;">
      <div><strong>${esc(u.display_name)}</strong> · <span class="badge badge-info">${esc(u.desk_label)}</span></div>
      <div class="panel-sub" style="margin-top:4px;">Username: <code>${esc(u.username)}</code> · Last updated: ${fmtTime(u.password_updated_at)}</div>
    </div>
    <form id="plas-change-pw-form">
      <div class="form-grid">
        <div class="form-field full"><label>Current PLAS Password</label><input type="password" class="input" name="current_password" required /></div>
        <div class="form-field full">
          <label>New Strong Password (min 8 chars, upper, lower, digit, symbol)</label>
          <input type="password" class="input" id="plas-new-pw" name="new_password" required />
          <div class="strength-bar"><div class="strength-fill" id="plas-strength-fill"></div></div>
          <span class="panel-sub" id="plas-strength-text">Strength: 0%</span>
        </div>
        <div class="form-field full"><label>Confirm New Password</label><input type="password" class="input" name="confirm_password" required /></div>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost btn-sm" id="modal-cancel">Close</button>
        <button type="submit" class="btn btn-primary btn-sm">Update PLAS Password</button>
      </div>
    </form>
  `);
  const newInp = document.getElementById("plas-new-pw");
  const fill = document.getElementById("plas-strength-fill");
  const txt = document.getElementById("plas-strength-text");
  newInp.oninput = () => {
    const s = calcPwStrength(newInp.value);
    fill.style.width = `${s}%`;
    fill.style.background = s < 60 ? "var(--rose)" : s < 100 ? "var(--amber)" : "var(--emerald)";
    txt.textContent = `Strength: ${s}% (${s === 100 ? "PLAS Compliant" : "Add upper/lower/digit/symbol"})`;
  };
  document.getElementById("modal-cancel").onclick = closeModal;
  document.getElementById("plas-change-pw-form").onsubmit = async (e) => {
    e.preventDefault();
    const fd = Object.fromEntries(new FormData(e.target));
    if (fd.new_password !== fd.confirm_password) return showToast("New passwords do not match.", "error");
    try {
      const res = await api.post("/api/plas/change-password", { current_password: fd.current_password, new_password: fd.new_password });
      state.activeUser = res.user;
      showToast(res.message, "success");
      closeModal();
      await refreshData();
    } catch (err) {
      showToast(err.message, "error");
    }
  };
}

function openPlasRotateModal(user) {
  openModal(`PLAS Credential Rotation · ${user.desk_label}`, `
    <form id="plas-rotate-form">
      <div class="form-grid">
        <div class="form-field full"><div class="panel-sub">Rotating credential for <strong>${esc(user.display_name)}</strong> (<code>${esc(user.username)}</code>). Leave custom password blank to auto-generate a LAPS-style one-time password.</div></div>
        <div class="form-field full"><label>Custom New Password (optional)</label><input type="text" class="input" name="new_password" placeholder="Leave blank for auto-generated strong password" /></div>
        <div class="form-field full"><label style="display:flex;align-items:center;gap:6px;font-weight:500;"><input type="checkbox" name="force_rotate" checked /> Require user to change password on next login</label></div>
      </div>
      <div id="rotated-secret-box" class="hidden glass-inset" style="padding:12px;margin-top:10px;"></div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost btn-sm" id="modal-cancel">Close</button>
        <button type="submit" class="btn btn-primary btn-sm">Rotate Desk Password</button>
      </div>
    </form>
  `);
  document.getElementById("modal-cancel").onclick = closeModal;
  document.getElementById("plas-rotate-form").onsubmit = async (e) => {
    e.preventDefault();
    const raw = new FormData(e.target);
    try {
      const res = await api.post("/api/plas/admin-rotate", {
        target_user_id: user.user_id,
        new_password: raw.get("new_password"),
        force_rotate: raw.get("force_rotate") === "on",
      });
      if (res.generated_password) {
        const box = document.getElementById("rotated-secret-box");
        box.innerHTML = `<strong>New One-Time PLAS Password (copy now):</strong> <code>${esc(res.generated_password)}</code>`;
        box.classList.remove("hidden");
      } else {
        closeModal();
      }
      showToast(`Rotated PLAS password for ${user.username}.`, "success");
      await refreshData();
    } catch (err) {
      showToast(err.message, "error");
    }
  };
}

// --- DOMAIN MODALS ---

function branchOptions(selected) {
  return (state.business.branches || [])
    .map((b) => `<option value="${esc(b)}" ${b === selected ? "selected" : ""}>${esc(b)}</option>`)
    .join("");
}

function openProductModal(prod = null) {
  openModal(prod ? `Edit ${prod.sku}` : "Add Medicine / Pharmacy Item", `
    <form id="modal-product-form">
      <div class="form-grid">
        <div class="form-field"><label>SKU</label><input class="input" name="sku" value="${esc(prod?.sku || "")}" ${prod ? "readonly" : "required"} placeholder="MED-VAC-200" /></div>
        <div class="form-field"><label>Category</label><input class="input" name="category" value="${esc(prod?.category || "Cold-Chain Biologics")}" required /></div>
        <div class="form-field full"><label>Medicine Name</label><input class="input" name="name" value="${esc(prod?.name || "")}" required /></div>
        ${prod ? "" : `<div class="form-field"><label>Initial Quantity</label><input type="number" min="0" class="input" name="quantity" value="25" required /></div>`}
        <div class="form-field"><label>Reorder Threshold</label><input type="number" min="0" class="input" name="reorder_level" value="${prod?.reorder_level ?? 15}" required /></div>
        <div class="form-field"><label>Unit Price (₹)</label><input type="number" min="0" step="0.01" class="input" name="unit_price" value="${prod?.unit_price ?? 500}" required /></div>
        <div class="form-field"><label>Campus / Hub</label><select class="input" name="branch">${branchOptions(prod?.branch || state.business.location)}</select></div>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost btn-sm" id="modal-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary btn-sm">${prod ? "Save Changes" : "Add Medicine"}</button>
      </div>
    </form>
  `);
  document.getElementById("modal-cancel").onclick = closeModal;
  document.getElementById("modal-product-form").onsubmit = async (e) => {
    e.preventDefault();
    const fd = Object.fromEntries(new FormData(e.target));
    try {
      if (prod) await api.put(`/api/products/${encodeURIComponent(prod.product_id)}`, fd);
      else await api.post("/api/products", fd);
      showToast(prod ? "Medicine updated." : "Medicine added.", "success");
      closeModal();
      await refreshData();
    } catch (err) {
      showToast(err.message, "error");
    }
  };
}

function openTxModal(preselectId = "", preselectType = "stock_out") {
  if (!state.products.length) return showToast("No medicines found in selected campus.", "error");
  const opts = state.products
    .map((p) => `<option value="${esc(p.product_id)}" ${p.product_id === preselectId ? "selected" : ""}>${esc(p.sku)} · ${esc(p.name)} (Qty: ${p.quantity})</option>`)
    .join("");
  openModal("Record Medicine Stock Movement", `
    <form id="modal-tx-form">
      <div class="form-grid">
        <div class="form-field full"><label>Medicine SKU</label><select class="input" name="product_id" required>${opts}</select></div>
        <div class="form-field">
          <label>Type</label>
          <select class="input" name="type" id="tx-type-sel">
            <option value="stock_in" ${preselectType === "stock_in" ? "selected" : ""}>Stock In (+)</option>
            <option value="stock_out" ${preselectType === "stock_out" ? "selected" : ""}>Dispense / Stock Out (-)</option>
            <option value="adjustment" ${preselectType === "adjustment" ? "selected" : ""}>Audit Adjustment (Set New Qty)</option>
          </select>
        </div>
        <div class="form-field">
          <label id="tx-qty-label">${preselectType === "adjustment" ? "New Target Qty" : "Quantity"}</label>
          <input type="number" min="${preselectType === "adjustment" ? 0 : 1}" class="input" name="quantity" value="5" required />
        </div>
        <div class="form-field full"><label>Reference Note</label><input class="input" name="note" placeholder="Batch intake / Outpatient dispense / Cycle audit" required /></div>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost btn-sm" id="modal-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary btn-sm">Post Transaction</button>
      </div>
    </form>
  `);
  const typeSel = document.getElementById("tx-type-sel");
  const qtyLabel = document.getElementById("tx-qty-label");
  typeSel.onchange = () => { qtyLabel.textContent = typeSel.value === "adjustment" ? "New Target Qty" : "Quantity"; };
  document.getElementById("modal-cancel").onclick = closeModal;
  document.getElementById("modal-tx-form").onsubmit = async (e) => {
    e.preventDefault();
    const fd = Object.fromEntries(new FormData(e.target));
    const payload = fd.type === "adjustment"
      ? { product_id: fd.product_id, type: "adjustment", new_quantity: Number(fd.quantity), note: fd.note }
      : { product_id: fd.product_id, type: fd.type, quantity: Number(fd.quantity), note: fd.note };
    try {
      await api.post("/api/inventory/transactions", payload);
      showToast("Medicine stock updated & alerts synced.", "success");
      closeModal();
      await refreshData();
    } catch (err) {
      showToast(err.message, "error");
    }
  };
}

function openQrLabelModal(prod) {
  openModal(`Medicine Label · ${prod.sku}`, `
    <div class="qr-card">
      <strong>${esc(prod.name)}</strong>
      <div class="panel-sub">${esc(prod.branch)} · Min: ${prod.reorder_level}</div>
      ${generateQrSvg(`${prod.sku}|${prod.barcode}`, 136)}
      ${generateBarcodeSvg(prod.barcode, 230, 52)}
      <div class="panel-sub">Scan <code>${esc(prod.barcode)}</code> or <code>${esc(prod.sku)}</code></div>
    </div>
  `);
}

function openBarcodeScannerModal() {
  const chips = state.products.slice(0, 4).map((p) => `<button type="button" class="btn btn-outline btn-xs scan-preset" data-code="${esc(p.barcode)}">${esc(p.sku)}</button>`).join("");
  openModal("Medicine Barcode / QR Scanner", `
    <form id="scanner-form">
      <div class="form-grid">
        <div class="form-field full"><label>Scanned Barcode or SKU</label><input class="input" id="scan-code-input" name="code" required /></div>
        <div class="form-field full"><label>Quick Scan Targets</label><div style="display:flex;gap:6px;flex-wrap:wrap;">${chips}</div></div>
        <div class="form-field"><label>Action</label><select class="input" name="type"><option value="stock_out">Dispense (-)</option><option value="stock_in">Intake (+)</option></select></div>
        <div class="form-field"><label>Quantity</label><input type="number" min="1" class="input" name="quantity" value="5" required /></div>
        <div class="form-field full"><label>Note</label><input class="input" name="note" value="Pharmacy barcode/QR scan" /></div>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost btn-sm" id="modal-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary btn-sm">Commit Scan</button>
      </div>
    </form>
  `);
  document.querySelectorAll(".scan-preset").forEach((b) => { b.onclick = () => { document.getElementById("scan-code-input").value = b.getAttribute("data-code"); }; });
  document.getElementById("modal-cancel").onclick = closeModal;
  document.getElementById("scanner-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const res = await api.post("/api/inventory/transactions", Object.fromEntries(new FormData(e.target)));
      showToast(`Scanned ${res.product.sku}: Qty now ${res.product.quantity}`, "success");
      closeModal();
      await refreshData();
    } catch (err) {
      showToast(err.message, "error");
    }
  };
}

function openCustomerModal(cust = null) {
  const statuses = ["Lead", "Enquiry", "Active", "Follow-up Needed", "Closed"];
  openModal(cust ? `Update Patient · ${cust.name}` : "Add Patient Record", `
    <form id="modal-customer-form">
      <div class="form-grid">
        <div class="form-field"><label>Patient Name</label><input class="input" name="name" value="${esc(cust?.name || "")}" required /></div>
        <div class="form-field"><label>Care Program / Ward</label><input class="input" name="company" value="${esc(cust?.company || "")}" required /></div>
        <div class="form-field"><label>Care Summary / Notes</label><input class="input" name="contact" value="${esc(cust?.contact || "Outpatient Follow-up")}" required /></div>
        <div class="form-field"><label>Status</label><select class="input" name="status">${statuses.map((s) => `<option value="${s}" ${cust?.status === s ? "selected" : ""}>${s}</option>`).join("")}</select></div>
        <div class="form-field"><label>Email</label><input type="email" class="input" name="email" value="${esc(cust?.sensitive_masked ? "" : cust?.email || "")}" /></div>
        <div class="form-field"><label>Phone</label><input class="input" name="phone" value="${esc(cust?.sensitive_masked ? "" : cust?.phone || "")}" /></div>
        <div class="form-field"><label>Est. Care Value (₹)</label><input type="number" min="0" class="input" name="estimated_value" value="${cust?.estimated_value ?? 45000}" /></div>
        <div class="form-field"><label>Campus</label><select class="input" name="branch">${branchOptions(cust?.branch || state.business.location)}</select></div>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost btn-sm" id="modal-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary btn-sm">${cust ? "Save Status" : "Add Patient"}</button>
      </div>
    </form>
  `);
  document.getElementById("modal-cancel").onclick = closeModal;
  document.getElementById("modal-customer-form").onsubmit = async (e) => {
    e.preventDefault();
    const fd = Object.fromEntries(new FormData(e.target));
    try {
      if (cust) await api.put(`/api/customers/${encodeURIComponent(cust.customer_id)}`, fd);
      else await api.post("/api/customers", fd);
      showToast("Patient record saved.", "success");
      closeModal();
      await refreshData();
    } catch (err) {
      showToast(err.message, "error");
    }
  };
}

function openInteractionModal(preselectCustId = "") {
  if (!state.customers.length) return showToast("No patient records found in selected campus.", "error");
  const opts = state.customers.map((c) => `<option value="${esc(c.customer_id)}" ${c.customer_id === preselectCustId ? "selected" : ""}>${esc(c.name)} (${esc(c.company)})</option>`).join("");
  openModal("Log Patient Care Note & Follow-Up", `
    <form id="modal-inter-form">
      <div class="form-grid">
        <div class="form-field full"><label>Patient</label><select class="input" name="customer_id" required>${opts}</select></div>
        <div class="form-field"><label>Channel</label><select class="input" name="interaction_type"><option>Ward Check</option><option>Call</option><option>Site Visit</option><option>Email</option></select></div>
        <div class="form-field"><label>Follow-Up Due Date</label><input type="date" class="input" name="follow_up_date" value="${todayStr()}" /></div>
        <div class="form-field full"><label>Clinical / Nursing Note</label><textarea class="input" name="note" rows="3" required></textarea></div>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost btn-sm" id="modal-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary btn-sm">Save Patient Note</button>
      </div>
    </form>
  `);
  document.getElementById("modal-cancel").onclick = closeModal;
  document.getElementById("modal-inter-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api.post("/api/interactions", Object.fromEntries(new FormData(e.target)));
      showToast("Patient note logged.", "success");
      closeModal();
      await refreshData();
    } catch (err) {
      showToast(err.message, "error");
    }
  };
}

function openEmployeeModal() {
  openModal("Register Healthcare Staff", `
    <form id="modal-emp-form">
      <div class="form-grid">
        <div class="form-field"><label>Staff ID</label><input class="input" name="emp_code" placeholder="HC-106" required /></div>
        <div class="form-field"><label>Full Name</label><input class="input" name="name" required /></div>
        <div class="form-field"><label>Department</label><input class="input" name="department" value="Nursing" required /></div>
        <div class="form-field"><label>Role Title</label><input class="input" name="role_title" value="Registered Nurse" required /></div>
        <div class="form-field"><label>Shift Start</label><input class="input" name="shift_start" value="08:00" required /></div>
        <div class="form-field"><label>Campus</label><select class="input" name="branch">${branchOptions(state.business.location)}</select></div>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost btn-sm" id="modal-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary btn-sm">Register Staff</button>
      </div>
    </form>
  `);
  document.getElementById("modal-cancel").onclick = closeModal;
  document.getElementById("modal-emp-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api.post("/api/employees", Object.fromEntries(new FormData(e.target)));
      showToast("Staff registered.", "success");
      closeModal();
      await refreshData();
    } catch (err) {
      showToast(err.message, "error");
    }
  };
}

function openCheckinModal() {
  const recs = state.attendanceData.records || [];
  if (!recs.length) return showToast("No staff found in selected campus.", "error");
  const opts = recs.map((r) => `<option value="${esc(r.employee_id)}">${esc(r.emp_code)} · ${esc(r.name)} (${esc(r.status)})</option>`).join("");
  openModal("Quick Staff Shift Check-In / Out", `
    <form id="modal-checkin-form">
      <div class="form-grid">
        <div class="form-field full"><label>Staff Member</label><select class="input" name="employee_id" required>${opts}</select></div>
        <div class="form-field"><label>Action</label><select class="input" name="action"><option value="check_in">Check In</option><option value="check_out">Check Out</option></select></div>
        <div class="form-field"><label>Date</label><input type="date" class="input" name="date" value="${esc(state.ui.attDate)}" required /></div>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost btn-sm" id="modal-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary btn-sm">Record Attendance</button>
      </div>
    </form>
  `);
  document.getElementById("modal-cancel").onclick = closeModal;
  document.getElementById("modal-checkin-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api.post("/api/attendance/checkin", Object.fromEntries(new FormData(e.target)));
      showToast("Shift entry recorded.", "success");
      closeModal();
      await refreshData();
    } catch (err) {
      showToast(err.message, "error");
    }
  };
}

function openAttendanceCorrectModal(rec) {
  const statuses = ["Present", "Late", "Checked Out", "Absent", "On Leave"];
  openModal(`Correct Shift · ${rec.emp_code} (${rec.name})`, `
    <form id="modal-correct-form">
      <div class="form-grid">
        <div class="form-field"><label>Status</label><select class="input" name="status">${statuses.map((s) => `<option value="${s}" ${rec.status === s ? "selected" : ""}>${s}</option>`).join("")}</select></div>
        <div class="form-field"><label>Date</label><input class="input" name="date" value="${esc(rec.date)}" readonly /></div>
        <div class="form-field"><label>Check-In</label><input class="input" name="check_in" value="${esc(rec.check_in || "08:00")}" /></div>
        <div class="form-field"><label>Check-Out</label><input class="input" name="check_out" value="${esc(rec.check_out || "")}" /></div>
        <div class="form-field full"><label>Audit Reason (Required)</label><input class="input" name="reason" required /></div>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost btn-sm" id="modal-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary btn-sm">Commit Audit Correction</button>
      </div>
    </form>
  `);
  document.getElementById("modal-cancel").onclick = closeModal;
  document.getElementById("modal-correct-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api.post("/api/attendance/correct", { ...Object.fromEntries(new FormData(e.target)), employee_id: rec.employee_id });
      showToast("Shift audited and saved.", "success");
      closeModal();
      await refreshData();
    } catch (err) {
      showToast(err.message, "error");
    }
  };
}

function openAmbulanceModal(amb = null) {
  const ambStatuses = ["Available", "Dispatched", "On Scene", "En Route to Hospital", "Cold-Chain Transit", "Maintenance"];
  const ambTypes = ["ALS ICU Ambulance", "BLS Emergency", "Cold-Chain Med Van", "Neonatal Transfer"];
  openModal(amb ? `Update Ambulance · ${amb.unit_code}` : "Register Ambulance / Transport Unit", `
    <form id="modal-amb-form">
      <div class="form-grid">
        ${
          amb
            ? ""
            : `<div class="form-field"><label>Unit Code</label><input class="input" name="unit_code" placeholder="AMB-105" required /></div>
               <div class="form-field"><label>Vehicle Reg No.</label><input class="input" name="vehicle_number" placeholder="TN-38-HC-1085" required /></div>
               <div class="form-field"><label>Ambulance Type</label><select class="input" name="ambulance_type">${ambTypes.map((t) => `<option>${t}</option>`).join("")}</select></div>`
        }
        <div class="form-field"><label>Driver Name</label><input class="input" name="driver_name" value="${esc(amb?.driver_name || "")}" required /></div>
        <div class="form-field"><label>Paramedic / Crew</label><input class="input" name="paramedic_name" value="${esc(amb?.paramedic_name || "")}" /></div>
        <div class="form-field"><label>Status</label><select class="input" name="status">${ambStatuses.map((s) => `<option value="${s}" ${amb?.status === s ? "selected" : ""}>${s}</option>`).join("")}</select></div>
        <div class="form-field"><label>Current Location</label><input class="input" name="current_location" value="${esc(amb?.current_location || state.business.location)}" required /></div>
        <div class="form-field"><label>Destination</label><input class="input" name="destination" value="${esc(amb?.destination || "Main Hospital Campus")}" /></div>
        ${amb ? "" : `<div class="form-field"><label>Home Campus</label><select class="input" name="branch">${branchOptions(state.business.location)}</select></div>`}
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost btn-sm" id="modal-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary btn-sm">${amb ? "Update Ambulance" : "Add Ambulance"}</button>
      </div>
    </form>
  `);
  document.getElementById("modal-cancel").onclick = closeModal;
  document.getElementById("modal-amb-form").onsubmit = async (e) => {
    e.preventDefault();
    const fd = Object.fromEntries(new FormData(e.target));
    try {
      if (amb) await api.put(`/api/ambulances/${encodeURIComponent(amb.ambulance_id)}`, fd);
      else await api.post("/api/ambulances", fd);
      showToast(amb ? "Ambulance route updated." : "Ambulance registered.", "success");
      closeModal();
      await refreshData();
    } catch (err) {
      showToast(err.message, "error");
    }
  };
}

function openOrderModal(ord = null) {
  const stages = ["Placed", "Processing", "Dispatched", "In Transit", "Delivered"];
  const hasProds = state.products && state.products.length > 0;
  const prodOpts = `<option value="">None</option>` + (state.products || []).map((p) => `<option value="${esc(p.product_id)}" ${ord?.product_id === p.product_id ? "selected" : ""}>${esc(p.sku)} · ${esc(p.name)}</option>`).join("");
  openModal(ord ? `Update Medicine Transport ${ord.order_id}` : "Create Medicine Transport Dispatch", `
    <form id="modal-order-form">
      <div class="form-grid">
        ${
          ord
            ? `
          <div class="form-field"><label>Dispatch Stage</label><select class="input" name="status">${stages.map((s) => `<option value="${s}" ${ord.status === s ? "selected" : ""}>${s}</option>`).join("")}</select></div>
          <div class="form-field"><label>Expected ETA</label><input type="date" class="input" name="expected_delivery" value="${esc(ord.expected_delivery)}" required /></div>
          ${ord.product_id ? `<div class="form-field full"><label style="display:flex;align-items:center;gap:6px;font-weight:500;"><input type="checkbox" name="auto_restock" checked /> Auto-receive +${ord.quantity} units into Pharmacy Stock when Delivered</label></div>` : ""}`
            : `
          <div class="form-field"><label>Carrier / Logistics</label><input class="input" name="supplier_name" required /></div>
          ${hasProds ? `<div class="form-field"><label>Linked Medicine SKU</label><select class="input" name="product_id">${prodOpts}</select></div>` : `<div class="form-field"><label>Destination Campus</label><select class="input" name="branch">${branchOptions(state.business.location)}</select></div>`}
          <div class="form-field full"><label>Medicine Cargo Summary</label><input class="input" name="item_summary" required /></div>
          <div class="form-field"><label>Quantity</label><input type="number" min="1" class="input" name="quantity" value="20" required /></div>
          <div class="form-field"><label>Expected ETA</label><input type="date" class="input" name="expected_delivery" value="${todayStr()}" required /></div>
          <div class="form-field"><label>Cargo Value (₹)</label><input type="number" min="0" class="input" name="order_value" value="25000" /></div>
          ${hasProds ? `<div class="form-field"><label>Destination Campus</label><select class="input" name="branch">${branchOptions(state.business.location)}</select></div>` : ""}`
        }
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost btn-sm" id="modal-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary btn-sm">${ord ? "Save Dispatch" : "Create Dispatch"}</button>
      </div>
    </form>
  `);
  document.getElementById("modal-cancel").onclick = closeModal;
  document.getElementById("modal-order-form").onsubmit = async (e) => {
    e.preventDefault();
    const raw = new FormData(e.target);
    const fd = Object.fromEntries(raw);
    fd.auto_restock = raw.get("auto_restock") === "on";
    try {
      if (ord) await api.put(`/api/orders/${encodeURIComponent(ord.order_id)}`, fd);
      else await api.post("/api/orders", fd);
      showToast("Medicine transport saved.", "success");
      closeModal();
      await refreshData();
    } catch (err) {
      showToast(err.message, "error");
    }
  };
}

function openUserModal() {
  openModal("Create PLAS Desk Account", `
    <form id="modal-user-form">
      <div class="form-grid">
        <div class="form-field"><label>PLAS Username</label><input class="input" name="username" placeholder="nurse.icu" required /></div>
        <div class="form-field"><label>Display Name</label><input class="input" name="display_name" required /></div>
        <div class="form-field"><label>Login Desk Role</label><select class="input" name="role"><option value="nurse">Nurse Desk (nurse)</option><option value="pharmacy">Pharmacy Desk (pharmacy)</option><option value="transport">Transport Desk (transport)</option><option value="admin">Admin Desk (admin)</option></select></div>
        <div class="form-field"><label>Department</label><input class="input" name="department" value="Nursing" required /></div>
        <div class="form-field full"><label>Email</label><input type="email" class="input" name="email" required /></div>
        <div class="form-field full"><label>Initial PLAS Password (min 8 chars + upper/lower/digit/symbol)</label><input type="password" class="input" name="password" required /></div>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost btn-sm" id="modal-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary btn-sm">Create Desk User</button>
      </div>
    </form>
  `);
  document.getElementById("modal-cancel").onclick = closeModal;
  document.getElementById("modal-user-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api.post("/api/users", Object.fromEntries(new FormData(e.target)));
      showToast("PLAS desk user created.", "success");
      closeModal();
      await refreshData();
    } catch (err) {
      showToast(err.message, "error");
    }
  };
}

// --- GLOBAL SHELL BINDINGS ---

document.querySelectorAll(".nav-item[data-view]").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.activeView = btn.getAttribute("data-view");
    els.sidebar.classList.remove("open");
    els.sidebarBackdrop.classList.remove("open");
    updateTopChrome();
    renderCurrentView();
  });
});

els.adminDeskTabs?.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-admin-view]");
  if (!btn) return;
  state.activeView = btn.getAttribute("data-admin-view");
  updateTopChrome();
  renderCurrentView();
});

document.getElementById("open-sidebar-btn").onclick = () => { els.sidebar.classList.add("open"); els.sidebarBackdrop.classList.add("open"); };
document.getElementById("close-sidebar-btn").onclick = () => { els.sidebar.classList.remove("open"); els.sidebarBackdrop.classList.remove("open"); };
els.sidebarBackdrop.onclick = () => { els.sidebar.classList.remove("open"); els.sidebarBackdrop.classList.remove("open"); };
document.getElementById("modal-close-btn").onclick = closeModal;
els.modalOverlay.addEventListener("click", (e) => { if (e.target === els.modalOverlay) closeModal(); });

const onCircadianChange = (e) => {
  state.circadianPref = e.target.value;
  localStorage.setItem("healthcare_circadian_pref", state.circadianPref);
  applyCircadianTheme();
};
els.circadianSelect.addEventListener("change", onCircadianChange);
els.loginCircadianSelect.addEventListener("change", onCircadianChange);

els.branchSelect.addEventListener("change", async (e) => {
  state.ui.branch = e.target.value;
  await refreshData();
});

document.getElementById("refresh-now-btn").onclick = async () => {
  await refreshData();
  showToast("Healthcare workspace synced.", "success");
};

document.getElementById("open-plas-btn").onclick = openPlasVaultModal;

document.getElementById("logout-btn").onclick = async () => {
  try {
    await api.post("/api/auth/logout", {}, { skipAuthRedirect: true });
  } catch { /* ignore */ }
  handleUnauthorized("");
};

document.getElementById("run-sim-btn").onclick = async () => {
  const scenario = document.getElementById("sim-scenario-select").value;
  try {
    const res = await api.post("/api/simulate", { scenario });
    showToast(res.message, "info");
    await refreshData();
  } catch (err) {
    showToast(err.message, "error");
  }
};

document.getElementById("reset-demo-btn").onclick = async () => {
  try {
    const res = await api.post("/api/reset-demo", {});
    showToast(res.message, "success");
    await refreshData();
  } catch (err) {
    showToast(err.message, "error");
  }
};

connectRealtimeStream({
  onStatusChange: (status) => {
    if (status === "live") {
      els.ssePill.classList.remove("offline");
      els.sseText.textContent = "SSE LIVE";
    } else if (status === "polling") {
      els.ssePill.classList.add("offline");
      els.sseText.textContent = "POLL SYNC";
    } else {
      els.ssePill.classList.add("offline");
      els.sseText.textContent = "RECONNECTING";
    }
  },
  onEvent: (ev) => {
    if ((ev.event === "ops_update" || ev.event === "poll_tick") && state.token) {
      refreshData(true);
    }
  },
});

applyCircadianTheme();
(async () => {
  if (!state.token) {
    await showLoginPortal();
    return;
  }
  try {
    await refreshData();
    if (state.activeUser) {
      state.activeView = DESK_DEFAULT_VIEW[state.activeUser.role] || "overview";
      updateTopChrome();
      renderCurrentView();
      els.loginPortal.classList.add("hidden");
      els.appShell.classList.remove("hidden");
    }
  } catch {
    await showLoginPortal();
  }
})();
