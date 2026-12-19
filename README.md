# Healthcare — Real-Time Operations Management System

A real-time healthcare operations management platform built for **IT HAPPENS @ RAALE #18 (Real-Time Industry Operations)** at Rathinam Technical Campus.

**Healthcare** replaces fragmented spreadsheets and manual coordination with a centralized, real-time hospital workspace featuring **Glassmorphism UI/UX**, **Circadian Adaptive Design**, **4 Role-Isolated Login Desks**, **PLAS Password Management**, **Live SSE Updates**, and **Adaptive Operational Alerts**.

---

## Key Features

### 1. Glassmorphism UI/UX & Circadian Adaptive Design
- **Frosted Glass Surfaces**: Translucent glass panels (`backdrop-filter: blur(18px)`), luminous hairline borders, and ambient gradient layers across desktop and mobile viewports.
- **Circadian Design Engine**: Automatically adjusts color temperature, brightness, and contrast across four shift phases based on local time (with an instant manual preview toggle):
  - **Morning Dawn (`06:00–11:59`)**: Crisp cool daylight glass.
  - **Clinical Daylight (`12:00–16:59`)**: Balanced teal/cobalt clinical contrast.
  - **Evening Warmth (`17:00–20:59`)**: Warm low-blue-light amber glass.
  - **Night Shift (`21:00–05:59`)**: Low-glare nocturnal dark glass for night ward, pharmacy, and ambulance staff.

### 2. 4 Dedicated Login Desks & Strict Access Control
Each operational team signs into its own dedicated desk, with per-tab session isolation (`sessionStorage`) so multiple desks can run side-by-side:

| Login Desk | Username | Demo Password | Access Scope |
|---|---|---|---|
| **Admin Desk** | `admin.ops` | `Admin@123` | **Full Access**: All-Desk Overview, Patient Details, Medicine Details, Staff Attendance & Audits, Ambulance & Transport, BI Reports, CSV/PDF Exports, Facility Setup & PLAS Vault |
| **Nurse Desk** | `nurse.ward` | `Nurse@123` | **Patient Details Only**: Patient profiles, care notes, scheduled follow-ups & overdue patient reminders |
| **Pharmacy Desk** | `pharmacy.disp` | `Pharma@123` | **Medicine Details Only**: Medicine formulary, stock-in/out/adjustments, barcode/QR scanner, predictive burn watch & low-stock alerts |
| **Transport Desk** | `transport.fleet` | `Trans@123` | **Ambulance & Medicine Transport Only**: Ambulance fleet routes/status (`Available`, `Dispatched`, `On Scene`, `En Route to Hospital`, `Cold-Chain Transit`) & 5-stage medicine transport dispatches |

> Non-admin desks are strictly enforced on the backend (`backend/rbac.py` & `backend/handlers.py`), returning `HTTP 403 Forbidden` for any out-of-scope endpoint.

### 3. PLAS (Password & Login Authentication System)
- **Salted PBKDF2-HMAC-SHA256** password hashing (`120,000` iterations) with Bearer session tokens (`plas_sessions`).
- **5-Attempt Account Lockout** (`HTTP 423`) + Admin unlock.
- **Password Policy & Strength Meter** (minimum 8 characters, uppercase, lowercase, digit, special character).
- **LAPS-Style Admin Credential Rotation** (`must_rotate` enforcement) and immutable **PLAS Security Audit Ledger** (`plas_login_logs`).

### 4. Real-Time Monitoring, Alerts & Business Intelligence
- **Server-Sent Events (SSE)** push stream (`/api/events`) with automatic polling fallback.
- **Adaptive Operational Insights & Alert Deduplication** (`backend/engine.py`):
  - Low-stock medicine alerts + replenishment recommendations.
  - Delayed medicine transport alerts past expected ETA.
  - Overdue patient care follow-up reminders.
  - Missing staff attendance check-in verification flags.
  - Sudden stock movement spike detection (flagged for review without claiming an unverified cause).
  - Predictive burn rate (`avg_daily_burn` & `days_to_stockout`).
- **Data Provenance**: Seeded demo records are labeled **`SAMPLE`**, real edits **`LIVE`**, and demo simulations **`SIMULATED`**.
- **Bonus Capabilities**: SVG QR/Barcode labels & scanner, SVG BI charts, multi-campus filtering, and role-checked CSV + printable PDF exports.

---

## Architecture

```mermaid
flowchart LR
    UI["Glassmorphism + Circadian Web UI (4 Login Desks)"] -->|"REST + Bearer Token"| API["Python ThreadingHTTPServer (backend/handlers.py)"]
    API -->|"RBAC & PLAS Auth"| SEC["backend/rbac.py & backend/plas.py"]
    API -->|"ACID Writes"| DB["SQLite WAL (backend/db.py)"]
    DB -->|"Signals & BI"| ENG["Adaptive Insights Engine (backend/engine.py)"]
    API -->|"Broadcast"| SSE["SSE EventBus (/api/events)"]
    SSE -->|"Live Refresh"| UI
```

---

## Folder Structure

```text
real-time-ops-platform/
├── app.py                   # Application CLI & HTTP server entrypoint
├── wsgi.py                  # PEP 3333 WSGI entrypoint (for PythonAnywhere)
├── vercel.json              # Vercel rewrites & function bundling config
├── api/
│   └── index.py             # Vercel Python Serverless WSGI entrypoint
├── requirements.txt         # Zero-dependency standard-library marker
├── start_platform.bat       # Windows one-click launcher
├── start_platform.ps1       # PowerShell launcher
├── README.md                # Main project documentation
├── LICENSE                  # MIT License
├── .gitignore               # Ignores __pycache__ and runtime SQLite DB files
├── backend/
│   ├── README.md            # Backend API, PLAS & RBAC documentation
│   ├── __init__.py
│   ├── db.py                # SQLite schema, WAL helpers & Healthcare sample seed
│   ├── plas.py              # PLAS PBKDF2 auth, lockout, rotation & sessions
│   ├── rbac.py              # 4-desk permission matrix & alert scoping
│   ├── engine.py            # Adaptive insights, alert deduplication & BI analytics
│   ├── events.py            # Thread-safe SSE EventBus
│   ├── handlers.py          # REST API router & CSV export handlers
│   ├── server.py            # Multi-threaded HTTP + SSE + static file server
│   └── wsgi_app.py          # WSGI application adapter for PythonAnywhere hosting
├── frontend/
│   ├── README.md            # Frontend Glassmorphism, Circadian & UI module guide
│   ├── index.html           # 4-Desk Login Portal + workspace shell
│   ├── styles.css           # Glassmorphism & 4-phase Circadian CSS themes
│   └── js/
│       ├── api.js           # REST client & SSE EventSource manager
│       ├── app.js           # State, Circadian clock engine, modals & routing
│       ├── views.js         # View renderers for Admin, Nurse, Pharmacy & Transport
│       ├── charts.js        # Zero-dependency SVG BI charts
│       └── qr.js            # Deterministic SVG QR & Barcode label generator
└── tests/
    ├── __init__.py
    └── test_platform.py     # Unit, PLAS, strict RBAC, SSE & persistence tests
```

---

## Quick Start

### Prerequisites
- Python **3.10+** (verified on Python **3.15.2** with zero external dependencies).

### Run Locally
```powershell
git clone <your-repo-url>
cd real-time-ops-platform
python app.py --open
```
*(On Windows with `python3.15`, run `python3.15 app.py --open` or double-click `start_platform.bat`.)*

Then visit `http://127.0.0.1:8080`.

### Deploy on PythonAnywhere (WSGI)
1. Open a **Bash console** on PythonAnywhere and clone the repository:
   ```bash
   git clone https://github.com/arshith22/healthcare-real-time-ops.git
   ```
2. Open the **Web** tab -> **Add a new web app** -> **Manual configuration** -> choose **Python 3.10+** (no `pip install` needed; zero external packages required).
3. Click the **WSGI configuration file** link and replace its contents with:
   ```python
   import sys
   path = '/home/<your_username>/healthcare-real-time-ops'
   if path not in sys.path:
       sys.path.insert(0, path)

   from wsgi import application
   ```
4. Click **Reload `<your_username>.pythonanywhere.com`** and open your site!

### Deploy on Vercel
1. Ensure [`vercel.json`](./vercel.json) and [`api/index.py`](./api/index.py) are in the repository (already included).
2. In Vercel, click **Add New... -> Project** and import `arshith22/healthcare-real-time-ops` from GitHub.
3. Keep Framework Preset as **Other** and click **Deploy** (zero build step or npm install required).

> **Note on Vercel persistence:** On Vercel serverless functions (`VERCEL=1`), SQLite runs in `/tmp/healthcare_ops.db` because `/var/task` is read-only. All 4 PLAS login desks and sample hospital records auto-seed cleanly on cold start, though edits persist only for the warm serverless container's lifetime (for permanent multi-instance persistence, use PythonAnywhere, a persistent VM, or an external database).

---

## Automated Tests

Run the full test suite (`8` end-to-end test suites covering PLAS auth/lockout/rotation, strict per-desk isolation for Nurse/Pharmacy/Transport, Admin full access + attendance audits, live HTTP + SSE broadcast, SQLite persistence, PythonAnywhere WSGI, and Vercel Serverless routing):

```powershell
python -m unittest discover -s tests -v
```

*(Or `python3.15 -m unittest discover -s tests -v` on this machine.)*

---

## Known Limitations & Scope Notes

- Demo desk accounts include a **Quick-Fill Demo Password** helper on the login portal for rapid hackathon evaluation; remove `demo_hint` in `backend/handlers.py` before deploying to production.
- Hardware barcode scanners and carrier GPS webhooks are simulated in-app and tagged `SIMULATED`.
- Uses local SQLite in WAL mode; suitable for single-node/clinic deployments and portable to PostgreSQL for multi-region scaling.
