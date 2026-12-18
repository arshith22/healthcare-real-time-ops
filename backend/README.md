# Backend Architecture (`backend/`)

Zero-dependency Python 3 standard-library backend powering **Healthcare** (`http.server.ThreadingHTTPServer`, `sqlite3`, `hashlib`, `csv`, `queue`).

## Modules

- **`db.py`**: SQLite schema (`businesses`, `users`, `plas_sessions`, `plas_login_logs`, `products`, `inventory_transactions`, `customers`, `interactions`, `employees`, `attendance`, `attendance_audits`, `ambulances`, `orders`, `activity_logs`, `alerts`), WAL configuration, and Healthcare demo seeding (`data_source = 'sample'`).
- **`plas.py`**: PLAS (Password & Login Authentication System) with PBKDF2-HMAC-SHA256 (`120,000` iterations), per-user random salts, password complexity checker, 5-attempt account lockout (`423`), Bearer session tokens, self-service password change, and Admin LAPS-style credential rotation.
- **`rbac.py`**: Strict permission sets for `admin`, `nurse`, `pharmacy`, and `transport`, plus alert-type scoping (`allowed_alert_record_types`).
- **`engine.py`**: Evaluates the 5 operational signals + predictive stockout burn rates, deduplicates unresolved alerts by `event_key`, auto-resolves cleared exceptions, and aggregates BI chart data.
- **`events.py`**: Thread-safe SSE `EventBus` broadcasting `ops_update` events to connected browser tabs.
- **`handlers.py`**: REST API router handling auth, PLAS management, medicines, patients, staff attendance & audits, ambulance fleet, medicine transport orders, analytics, CSV exports, simulations, and demo resets.
- **`server.py`**: Multi-threaded HTTP server serving `/api/*`, `/api/events` (SSE), and static files from `frontend/`.
