"""SQLite database schema, thread-safe helpers, and Healthcare sample data seeding."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "ops_platform.db"


def utc_now_iso() -> str:
    """Return current local-aware ISO timestamp truncated to seconds."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def today_iso() -> str:
    """Return local ISO date YYYY-MM-DD."""
    return date.today().isoformat()


def new_id(prefix: str) -> str:
    """Generate a compact readable unique ID with a domain prefix."""
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


def get_db_path() -> Path:
    env_path = os.environ.get("OPS_DB_PATH")
    if env_path:
        return Path(env_path)
    if os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"):
        return Path("/tmp/healthcare_ops.db")
    return DEFAULT_DB_PATH


def connect_db(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextmanager
def db_session(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = connect_db(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS businesses (
    business_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    industry TEXT NOT NULL,
    location TEXT NOT NULL,
    branches_json TEXT NOT NULL,
    enabled_modules_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    business_id TEXT NOT NULL,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'nurse', 'pharmacy', 'transport')),
    desk_label TEXT NOT NULL,
    department TEXT NOT NULL,
    email TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    password_salt TEXT NOT NULL,
    password_updated_at TEXT NOT NULL,
    must_rotate INTEGER NOT NULL DEFAULT 0,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    last_login_at TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (business_id) REFERENCES businesses(business_id)
);

CREATE TABLE IF NOT EXISTS plas_sessions (
    token TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    desk_role TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS plas_login_logs (
    log_id TEXT PRIMARY KEY,
    user_id TEXT,
    username TEXT NOT NULL,
    desk_role TEXT NOT NULL,
    event_type TEXT NOT NULL,
    detail TEXT NOT NULL,
    success INTEGER NOT NULL,
    timestamp TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    product_id TEXT PRIMARY KEY,
    business_id TEXT NOT NULL,
    sku TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity >= 0),
    reorder_level INTEGER NOT NULL CHECK (reorder_level >= 0),
    unit_price REAL NOT NULL DEFAULT 0.0,
    branch TEXT NOT NULL,
    barcode TEXT NOT NULL,
    data_source TEXT NOT NULL DEFAULT 'live',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (business_id) REFERENCES businesses(business_id)
);

CREATE TABLE IF NOT EXISTS inventory_transactions (
    transaction_id TEXT PRIMARY KEY,
    product_id TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('stock_in', 'stock_out', 'adjustment')),
    quantity INTEGER NOT NULL,
    previous_qty INTEGER NOT NULL,
    new_qty INTEGER NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    timestamp TEXT NOT NULL,
    user_id TEXT NOT NULL,
    data_source TEXT NOT NULL DEFAULT 'live',
    FOREIGN KEY (product_id) REFERENCES products(product_id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY,
    business_id TEXT NOT NULL,
    name TEXT NOT NULL,
    company TEXT NOT NULL,
    contact TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (status IN ('Lead', 'Enquiry', 'Active', 'Follow-up Needed', 'Closed')),
    segment TEXT NOT NULL DEFAULT 'Outpatient',
    estimated_value REAL NOT NULL DEFAULT 0.0,
    branch TEXT NOT NULL,
    data_source TEXT NOT NULL DEFAULT 'live',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (business_id) REFERENCES businesses(business_id)
);

CREATE TABLE IF NOT EXISTS interactions (
    interaction_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    interaction_type TEXT NOT NULL DEFAULT 'Call',
    note TEXT NOT NULL,
    follow_up_date TEXT,
    status TEXT NOT NULL CHECK (status IN ('Pending', 'Completed', 'Overdue')),
    timestamp TEXT NOT NULL,
    user_id TEXT NOT NULL,
    data_source TEXT NOT NULL DEFAULT 'live',
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS employees (
    employee_id TEXT PRIMARY KEY,
    business_id TEXT NOT NULL,
    emp_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    department TEXT NOT NULL,
    role_title TEXT NOT NULL,
    branch TEXT NOT NULL,
    shift_start TEXT NOT NULL DEFAULT '08:00',
    active INTEGER NOT NULL DEFAULT 1,
    data_source TEXT NOT NULL DEFAULT 'live',
    FOREIGN KEY (business_id) REFERENCES businesses(business_id)
);

CREATE TABLE IF NOT EXISTS attendance (
    attendance_id TEXT PRIMARY KEY,
    employee_id TEXT NOT NULL,
    date TEXT NOT NULL,
    check_in TEXT,
    check_out TEXT,
    status TEXT NOT NULL CHECK (status IN ('Present', 'Late', 'Checked Out', 'Absent', 'On Leave', 'Missing')),
    corrected_by TEXT,
    correction_reason TEXT,
    updated_at TEXT NOT NULL,
    data_source TEXT NOT NULL DEFAULT 'live',
    UNIQUE (employee_id, date),
    FOREIGN KEY (employee_id) REFERENCES employees(employee_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS attendance_audits (
    audit_id TEXT PRIMARY KEY,
    attendance_id TEXT NOT NULL,
    employee_id TEXT NOT NULL,
    changed_by TEXT NOT NULL,
    old_status TEXT,
    new_status TEXT NOT NULL,
    old_check_in TEXT,
    new_check_in TEXT,
    old_check_out TEXT,
    new_check_out TEXT,
    reason TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    FOREIGN KEY (attendance_id) REFERENCES attendance(attendance_id) ON DELETE CASCADE,
    FOREIGN KEY (employee_id) REFERENCES employees(employee_id) ON DELETE CASCADE,
    FOREIGN KEY (changed_by) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    business_id TEXT NOT NULL,
    supplier_id TEXT NOT NULL,
    supplier_name TEXT NOT NULL,
    product_id TEXT,
    item_summary TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    order_value REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL CHECK (status IN ('Placed', 'Processing', 'Dispatched', 'In Transit', 'Delivered')),
    expected_delivery TEXT NOT NULL,
    is_delayed INTEGER NOT NULL DEFAULT 0,
    responsible_user_id TEXT NOT NULL,
    branch TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    data_source TEXT NOT NULL DEFAULT 'live',
    FOREIGN KEY (business_id) REFERENCES businesses(business_id),
    FOREIGN KEY (product_id) REFERENCES products(product_id) ON DELETE SET NULL,
    FOREIGN KEY (responsible_user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS ambulances (
    ambulance_id TEXT PRIMARY KEY,
    business_id TEXT NOT NULL,
    unit_code TEXT NOT NULL UNIQUE,
    vehicle_number TEXT NOT NULL,
    ambulance_type TEXT NOT NULL,
    driver_name TEXT NOT NULL,
    paramedic_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (status IN ('Available', 'Dispatched', 'On Scene', 'En Route to Hospital', 'Cold-Chain Transit', 'Maintenance')),
    current_location TEXT NOT NULL,
    destination TEXT NOT NULL DEFAULT '',
    branch TEXT NOT NULL,
    data_source TEXT NOT NULL DEFAULT 'live',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (business_id) REFERENCES businesses(business_id)
);

CREATE TABLE IF NOT EXISTS activity_logs (
    activity_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    user_name TEXT NOT NULL,
    user_role TEXT NOT NULL,
    action TEXT NOT NULL,
    record_type TEXT NOT NULL,
    record_id TEXT NOT NULL,
    summary TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    data_source TEXT NOT NULL DEFAULT 'live'
);

CREATE TABLE IF NOT EXISTS alerts (
    alert_id TEXT PRIMARY KEY,
    event_key TEXT NOT NULL,
    type TEXT NOT NULL,
    priority TEXT NOT NULL CHECK (priority IN ('Critical', 'High', 'Medium', 'Low')),
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    suggestion TEXT NOT NULL,
    record_type TEXT NOT NULL,
    record_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'acknowledged', 'resolved')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_tx_product_ts ON inventory_transactions(product_id, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_att_date ON attendance(date);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status, expected_delivery);
CREATE INDEX IF NOT EXISTS idx_alerts_status_key ON alerts(status, event_key);
CREATE INDEX IF NOT EXISTS idx_logs_ts ON activity_logs(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_plas_logs_ts ON plas_login_logs(timestamp DESC);
"""


def _needs_schema_upgrade(conn: sqlite3.Connection) -> bool:
    tbl = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='users'"
    ).fetchone()
    if tbl is None:
        return False
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
    return "password_hash" not in cols or "desk_label" not in cols


def init_db(db_path: Path | None = None, seed_if_empty: bool = True) -> None:
    """Initialize Healthcare SQLite schema (upgrading legacy schema if present) and seed sample data."""
    with db_session(db_path) as conn:
        if _needs_schema_upgrade(conn):
            conn.executescript(
                """
                PRAGMA foreign_keys = OFF;
                DROP TABLE IF EXISTS attendance_audits;
                DROP TABLE IF EXISTS attendance;
                DROP TABLE IF EXISTS employees;
                DROP TABLE IF EXISTS interactions;
                DROP TABLE IF EXISTS customers;
                DROP TABLE IF EXISTS orders;
                DROP TABLE IF EXISTS inventory_transactions;
                DROP TABLE IF EXISTS products;
                DROP TABLE IF EXISTS alerts;
                DROP TABLE IF EXISTS activity_logs;
                DROP TABLE IF EXISTS plas_login_logs;
                DROP TABLE IF EXISTS plas_sessions;
                DROP TABLE IF EXISTS users;
                DROP TABLE IF EXISTS businesses;
                PRAGMA foreign_keys = ON;
                """
            )
        conn.executescript(SCHEMA_SQL)
        if seed_if_empty:
            existing = conn.execute("SELECT COUNT(*) AS cnt FROM businesses").fetchone()["cnt"]
            if existing == 0:
                seed_sample_data(conn)
                from .engine import sync_operational_alerts

                sync_operational_alerts(conn)
            elif conn.execute("SELECT COUNT(*) AS cnt FROM ambulances").fetchone()["cnt"] == 0:
                seed_ambulances(conn)


def reset_sample_data(db_path: Path | None = None) -> None:
    """Wipe operational records and restore deterministic Healthcare sample demo data."""
    with db_session(db_path) as conn:
        conn.executescript(
            """
            DELETE FROM attendance_audits;
            DELETE FROM attendance;
            DELETE FROM employees;
            DELETE FROM interactions;
            DELETE FROM customers;
            DELETE FROM ambulances;
            DELETE FROM orders;
            DELETE FROM inventory_transactions;
            DELETE FROM products;
            DELETE FROM alerts;
            DELETE FROM activity_logs;
            DELETE FROM plas_login_logs;
            DELETE FROM plas_sessions;
            DELETE FROM users;
            DELETE FROM businesses;
            """
        )
        seed_sample_data(conn)
        from .engine import sync_operational_alerts

        sync_operational_alerts(conn)


def _ts_days_ago(days: int, hour: int = 10, minute: int = 0) -> str:
    dt = datetime.now().astimezone() - timedelta(days=days)
    dt = dt.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return dt.isoformat(timespec="seconds")


def _date_offset(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


def seed_sample_data(conn: sqlite3.Connection) -> None:
    """Populate realistic Healthcare clinical, pharmacy, nursing & transport demo data."""
    from .plas import DEMO_DESK_CREDENTIALS, hash_password

    now = utc_now_iso()
    today = today_iso()
    biz_id = "BIZ-HC-01"
    branches = [
        "Main Hospital Campus",
        "Central Pharmacy & Cold-Chain Hub",
        "North Outpatient & Emergency Wing",
    ]
    modules = ["inventory", "customers", "employees", "supply_chain"]

    conn.execute(
        """
        INSERT INTO businesses (business_id, name, industry, location, branches_json, enabled_modules_json, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            biz_id,
            "Healthcare Operations Hub",
            "Multi-Specialty Clinical, Pharmacy & Medical Logistics",
            "Main Hospital Campus",
            json.dumps(branches),
            json.dumps(modules),
            now,
        ),
    )

    desk_users = [
        ("USR-ADMIN", "admin.ops", "Dr. Arjun Nair", "admin", "Admin Desk", "Hospital Administration", "admin@healthcare-ops.org"),
        ("USR-NURSE", "nurse.ward", "Priya Raman, RN", "nurse", "Nurse Desk", "ICU & Inpatient Nursing", "nurse.ward@healthcare-ops.org"),
        ("USR-PHARM", "pharmacy.disp", "Kavya Menon, RPh", "pharmacy", "Pharmacy Desk", "Clinical Dispensary", "pharmacy@healthcare-ops.org"),
        ("USR-TRANS", "transport.fleet", "Karthik Raja", "transport", "Transport Desk", "Cold-Chain & Ambulance Logistics", "transport@healthcare-ops.org"),
    ]
    for uid, uname, dname, role, dlabel, dept, email in desk_users:
        pw_hash, pw_salt = hash_password(DEMO_DESK_CREDENTIALS[uname])
        conn.execute(
            """
            INSERT INTO users (
                user_id, business_id, username, display_name, role, desk_label,
                department, email, password_hash, password_salt, password_updated_at,
                must_rotate, failed_attempts, locked_until, last_login_at, active
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, NULL, NULL, 1)
            """,
            (uid, biz_id, uname, dname, role, dlabel, dept, email, pw_hash, pw_salt, now),
        )

    conn.execute(
        """
        INSERT INTO plas_login_logs (log_id, user_id, username, desk_role, event_type, detail, success, timestamp)
        VALUES (?, 'USR-ADMIN', 'admin.ops', 'admin', 'PLAS_INITIALIZED', 'Seeded PBKDF2-SHA256 desk credentials for Admin, Nurse, Pharmacy & Transport', 1, ?)
        """,
        (new_id("PLAS"), now),
    )

    # Medical & Pharmacy Inventory SKUs
    products = [
        ("PRD-101", biz_id, "MED-AMX-500", "Amoxicillin 500mg Strip Packs", "Antibiotics", 42, 20, 185.0, "Central Pharmacy & Cold-Chain Hub", "8904010050011", "sample", _ts_days_ago(0, 9, 15)),
        ("PRD-102", biz_id, "MED-INS-100", "Insulin Glargine Cold-Chain Vials", "Cold-Chain Biologics", 9, 15, 1450.0, "Central Pharmacy & Cold-Chain Hub", "8904010010022", "sample", _ts_days_ago(0, 8, 40)),  # Low stock!
        ("PRD-103", biz_id, "SUP-GLV-NTR", "Sterile Nitrile Examination Gloves (Box)", "Surgical PPE", 65, 25, 420.0, "Main Hospital Campus", "8904010080133", "sample", _ts_days_ago(1, 16, 20)),
        ("PRD-104", biz_id, "MED-OXY-50", "Portable Medical Oxygen Regulators", "Respiratory Care", 18, 12, 3600.0, "North Outpatient & Emergency Wing", "8904010068044", "sample", _ts_days_ago(1, 11, 10)),
        ("PRD-105", biz_id, "SUP-IV-CATH", "IV Cannula 20G Safety Catheters", "Ward Consumables", 34, 15, 95.0, "Main Hospital Campus", "8904010051255", "sample", _ts_days_ago(2, 14, 5)),
        ("PRD-106", biz_id, "EQP-SPO2-PRB", "Pulse Oximeter Reusable Sensor Probes", "Diagnostics", 14, 8, 4950.0, "North Outpatient & Emergency Wing", "8904010024066", "sample", _ts_days_ago(1, 15, 30)),
    ]
    conn.executemany(
        """
        INSERT INTO products (product_id, business_id, sku, name, category, quantity, reorder_level, unit_price, branch, barcode, data_source, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        products,
    )

    txs = [
        ("TX-9001", "PRD-101", "stock_in", 60, 10, 70, "Central dispensary batch intake", _ts_days_ago(4, 10, 0), "USR-PHARM", "sample"),
        ("TX-9002", "PRD-101", "stock_out", 14, 70, 56, "General Ward A medication round", _ts_days_ago(3, 14, 30), "USR-NURSE", "sample"),
        ("TX-9003", "PRD-101", "stock_out", 14, 56, 42, "Outpatient pharmacy dispense", _ts_days_ago(1, 11, 20), "USR-PHARM", "sample"),
        ("TX-9004", "PRD-102", "stock_out", 8, 25, 17, "Endocrinology ward issue", _ts_days_ago(3, 15, 10), "USR-NURSE", "sample"),
        ("TX-9005", "PRD-102", "stock_out", 8, 17, 9, "Emergency glycemic tray refill", _ts_days_ago(0, 8, 40), "USR-PHARM", "sample"),
        ("TX-9006", "PRD-103", "stock_in", 40, 40, 80, "PPE cleanroom replenishment", _ts_days_ago(4, 9, 45), "USR-PHARM", "sample"),
        ("TX-9007", "PRD-103", "stock_out", 15, 80, 65, "ICU sterile prep consumption", _ts_days_ago(1, 16, 20), "USR-NURSE", "sample"),
        ("TX-9008", "PRD-104", "stock_out", 6, 30, 24, "Ambulance bay oxygen rig check", _ts_days_ago(2, 13, 0), "USR-TRANS", "sample"),
        ("TX-9009", "PRD-104", "stock_out", 6, 24, 18, "ER triage cylinder assembly", _ts_days_ago(1, 11, 10), "USR-NURSE", "sample"),
        ("TX-9010", "PRD-105", "stock_out", 6, 40, 34, "Day-care infusion suite restock", _ts_days_ago(2, 14, 5), "USR-NURSE", "sample"),
    ]
    conn.executemany(
        """
        INSERT INTO inventory_transactions (transaction_id, product_id, type, quantity, previous_qty, new_qty, note, timestamp, user_id, data_source)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        txs,
    )

    customers = [
        ("CUS-201", biz_id, "Meera Krishnan", "Cardiology Care Referral", "Post-Op Discharge Follow-up", "meera.k@caremail.in", "+91-98422-11204", "Follow-up Needed", "Inpatient Referral", 42500.0, "Main Hospital Campus", "sample", _ts_days_ago(2, 15, 0)),
        ("CUS-202", biz_id, "Dr. Vikram Deshmukh", "Deccan Community Clinic", "Partner Medical Director", "vikram@deccanclinic.org", "+91-98801-44319", "Active", "Partner Clinic", 185000.0, "Central Pharmacy & Cold-Chain Hub", "sample", _ts_days_ago(1, 12, 30)),
        ("CUS-203", biz_id, "Sathish Kumar", "Pulmonology Outpatient Care", "Home Oxygen Therapy Patient", "sathish.k@caremail.in", "+91-94440-77190", "Enquiry", "Outpatient", 29500.0, "North Outpatient & Emergency Wing", "sample", _ts_days_ago(0, 9, 45)),
        ("CUS-204", biz_id, "Ananya Iyer", "Southern Diagnostics Center", "Lab Sample Partner", "ananya@southerndx.in", "+91-97890-55211", "Lead", "Diagnostics", 95000.0, "Main Hospital Campus", "sample", _ts_days_ago(3, 17, 10)),
        ("CUS-205", biz_id, "Rohan Kulkarni", "Corporate Health Wellness Plan", "Employer Health Coordinator", "rohan@healthplan.in", "+91-99002-33812", "Closed", "Corporate Care", 240000.0, "Main Hospital Campus", "sample", _ts_days_ago(4, 16, 0)),
    ]
    conn.executemany(
        """
        INSERT INTO customers (customer_id, business_id, name, company, contact, email, phone, status, segment, estimated_value, branch, data_source, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        customers,
    )

    interactions = [
        ("INT-301", "CUS-201", "Call", "Nurse discharge check due for vitals review & insulin titration confirmation.", _date_offset(-2), "Pending", _ts_days_ago(3, 15, 0), "USR-NURSE", "sample"),
        ("INT-302", "CUS-202", "Site Visit", "Verified cold-chain vaccine & antibiotic courier SLA with partner clinic.", _date_offset(2), "Pending", _ts_days_ago(1, 12, 30), "USR-PHARM", "sample"),
        ("INT-303", "CUS-203", "Call", "Confirmed home oxygen regulator pressure check and refill schedule.", _date_offset(1), "Pending", _ts_days_ago(0, 9, 45), "USR-NURSE", "sample"),
        ("INT-304", "CUS-204", "Email", "Shared specimen transport pickup schedule and sterile kit catalog.", _date_offset(3), "Completed", _ts_days_ago(3, 17, 10), "USR-ADMIN", "sample"),
    ]
    conn.executemany(
        """
        INSERT INTO interactions (interaction_id, customer_id, interaction_type, note, follow_up_date, status, timestamp, user_id, data_source)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        interactions,
    )

    employees = [
        ("EMP-001", biz_id, "HC-101", "Divya Senthil, RN", "Nursing", "ICU Charge Nurse", "Main Hospital Campus", "08:00", 1, "sample"),
        ("EMP-002", biz_id, "HC-102", "Kavya Menon, RPh", "Pharmacy", "Lead Clinical Pharmacist", "Central Pharmacy & Cold-Chain Hub", "08:30", 1, "sample"),
        ("EMP-003", biz_id, "HC-103", "Nithya Prakash, RN", "Nursing", "ER Triage Nurse", "North Outpatient & Emergency Wing", "08:30", 1, "sample"),
        ("EMP-004", biz_id, "HC-104", "Suresh Babu", "Transport", "Cold-Chain Fleet Coordinator", "Central Pharmacy & Cold-Chain Hub", "08:00", 1, "sample"),
        ("EMP-005", biz_id, "HC-105", "Harishankar V", "Transport", "Emergency Medical Courier", "Main Hospital Campus", "08:30", 1, "sample"),
    ]
    conn.executemany(
        """
        INSERT INTO employees (employee_id, business_id, emp_code, name, department, role_title, branch, shift_start, active, data_source)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        employees,
    )

    att_rows = [
        ("ATT-D3-1", "EMP-001", _date_offset(-3), "07:55", "16:10", "Checked Out", None, None, _ts_days_ago(3, 16, 10), "sample"),
        ("ATT-D3-2", "EMP-002", _date_offset(-3), "08:25", "17:05", "Checked Out", None, None, _ts_days_ago(3, 17, 5), "sample"),
        ("ATT-D3-3", "EMP-003", _date_offset(-3), "08:42", "17:15", "Checked Out", None, None, _ts_days_ago(3, 17, 15), "sample"),
        ("ATT-D3-4", "EMP-004", _date_offset(-3), "07:58", "16:40", "Checked Out", None, None, _ts_days_ago(3, 16, 40), "sample"),
        ("ATT-D3-5", "EMP-005", _date_offset(-3), None, None, "Absent", None, None, _ts_days_ago(3, 10, 0), "sample"),
        ("ATT-D2-1", "EMP-001", _date_offset(-2), "07:57", "16:05", "Checked Out", None, None, _ts_days_ago(2, 16, 5), "sample"),
        ("ATT-D2-2", "EMP-002", _date_offset(-2), "08:28", "17:00", "Checked Out", None, None, _ts_days_ago(2, 17, 0), "sample"),
        ("ATT-D2-3", "EMP-003", _date_offset(-2), "08:26", "16:50", "Checked Out", None, None, _ts_days_ago(2, 16, 50), "sample"),
        ("ATT-D2-4", "EMP-004", _date_offset(-2), "07:58", "16:45", "Checked Out", "USR-ADMIN", "Corrected ambulance bay badge scan delay", _ts_days_ago(2, 17, 0), "sample"),
        ("ATT-D2-5", "EMP-005", _date_offset(-2), "08:29", "17:02", "Checked Out", None, None, _ts_days_ago(2, 17, 2), "sample"),
        ("ATT-D1-1", "EMP-001", _date_offset(-1), "07:54", "16:00", "Checked Out", None, None, _ts_days_ago(1, 16, 0), "sample"),
        ("ATT-D1-2", "EMP-002", _date_offset(-1), "08:22", "17:00", "Checked Out", None, None, _ts_days_ago(1, 17, 0), "sample"),
        ("ATT-D1-3", "EMP-003", _date_offset(-1), "08:50", "17:10", "Late", None, None, _ts_days_ago(1, 8, 50), "sample"),
        ("ATT-D1-4", "EMP-004", _date_offset(-1), "07:59", "16:35", "Checked Out", None, None, _ts_days_ago(1, 16, 35), "sample"),
        ("ATT-D1-5", "EMP-005", _date_offset(-1), "08:26", "17:00", "Checked Out", None, None, _ts_days_ago(1, 17, 0), "sample"),
        ("ATT-TD-1", "EMP-001", today, "07:56", None, "Present", None, None, _ts_days_ago(0, 7, 56), "sample"),
        ("ATT-TD-2", "EMP-002", today, "08:24", None, "Present", None, None, _ts_days_ago(0, 8, 24), "sample"),
        ("ATT-TD-3", "EMP-003", today, "08:48", None, "Late", None, None, _ts_days_ago(0, 8, 48), "sample"),
        ("ATT-TD-4", "EMP-004", today, "07:58", None, "Present", None, None, _ts_days_ago(0, 7, 58), "sample"),
    ]
    conn.executemany(
        """
        INSERT INTO attendance (attendance_id, employee_id, date, check_in, check_out, status, corrected_by, correction_reason, updated_at, data_source)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        att_rows,
    )

    conn.execute(
        """
        INSERT INTO attendance_audits (audit_id, attendance_id, employee_id, changed_by, old_status, new_status, old_check_in, new_check_in, old_check_out, new_check_out, reason, timestamp)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "AUD-1001",
            "ATT-D2-4",
            "EMP-004",
            "USR-ADMIN",
            "Late",
            "Checked Out",
            "08:19",
            "07:58",
            "16:45",
            "16:45",
            "Corrected ambulance bay badge scan delay",
            _ts_days_ago(2, 17, 0),
        ),
    )

    orders = [
        ("ORD-501", biz_id, "SUP-01", "CryoMed Cold-Chain Logistics", "PRD-102", "Insulin Glargine Cold-Chain Vials (Urgent Refill)", 30, 43500.0, "In Transit", _date_offset(-1), 1, "USR-TRANS", "Central Pharmacy & Cold-Chain Hub", _ts_days_ago(0, 8, 15), "sample"),
        ("ORD-502", biz_id, "SUP-02", "MedSupply Pharma Distributors", "PRD-101", "Amoxicillin 500mg Strip Packs Bulk", 50, 9250.0, "Dispatched", _date_offset(2), 0, "USR-PHARM", "Central Pharmacy & Cold-Chain Hub", _ts_days_ago(0, 10, 0), "sample"),
        ("ORD-503", biz_id, "SUP-03", "AeroHealth Diagnostics Supply", "PRD-106", "Pulse Oximeter Reusable Probes", 10, 49500.0, "Processing", _date_offset(4), 0, "USR-ADMIN", "North Outpatient & Emergency Wing", _ts_days_ago(1, 14, 30), "sample"),
        ("ORD-504", biz_id, "SUP-04", "MedGas Respiratory Fleet", "PRD-104", "Portable Medical Oxygen Regulators", 12, 43200.0, "Delivered", _date_offset(-2), 0, "USR-TRANS", "North Outpatient & Emergency Wing", _ts_days_ago(2, 16, 45), "sample"),
        ("ORD-505", biz_id, "SUP-02", "MedSupply Pharma Distributors", "PRD-105", "IV Cannula 20G Safety Catheters", 25, 2375.0, "Placed", _date_offset(5), 0, "USR-PHARM", "Main Hospital Campus", _ts_days_ago(0, 11, 5), "sample"),
    ]
    conn.executemany(
        """
        INSERT INTO orders (order_id, business_id, supplier_id, supplier_name, product_id, item_summary, quantity, order_value, status, expected_delivery, is_delayed, responsible_user_id, branch, updated_at, data_source)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        orders,
    )

    seed_ambulances(conn)

    logs = [
        ("ACT-7001", "USR-PHARM", "Kavya Menon, RPh", "pharmacy", "STOCK_OUT", "product", "PRD-102", "Issued 8 vials of MED-INS-100 to ER tray (Qty 17 -> 9)", _ts_days_ago(0, 8, 40), "sample"),
        ("ACT-7002", "USR-TRANS", "Karthik Raja", "transport", "ORDER_STATUS", "order", "ORD-501", "Cold-chain order ORD-501 In Transit (past expected delivery)", _ts_days_ago(0, 8, 15), "sample"),
        ("ACT-7003", "USR-NURSE", "Priya Raman, RN", "nurse", "CUSTOMER_INTERACTION", "customer", "CUS-203", "Logged outpatient oxygen refill check for Sathish Kumar", _ts_days_ago(0, 9, 45), "sample"),
        ("ACT-7004", "USR-ADMIN", "Dr. Arjun Nair", "admin", "ATTENDANCE_CORRECT", "attendance", "ATT-D2-4", "Audited shift correction for Suresh Babu (HC-104)", _ts_days_ago(2, 17, 0), "sample"),
    ]
    conn.executemany(
        """
        INSERT INTO activity_logs (activity_id, user_id, user_name, user_role, action, record_type, record_id, summary, timestamp, data_source)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        logs,
    )


def seed_ambulances(conn: sqlite3.Connection) -> None:
    """Seed realistic Healthcare ambulance fleet & cold-chain medical transport units."""
    biz = conn.execute("SELECT business_id FROM businesses LIMIT 1").fetchone()
    biz_id = biz["business_id"] if biz else "BIZ-HC-01"
    ambulances = [
        ("AMB-001", biz_id, "AMB-101", "TN-38-HC-1081", "ALS ICU Ambulance", "Ramesh Kumar", "Divya RN", "En Route to Hospital", "RS Puram Sector 4", "Main Hospital Campus", "Main Hospital Campus", "sample", _ts_days_ago(0, 18, 5)),
        ("AMB-002", biz_id, "AMB-102", "TN-38-HC-1082", "Cold-Chain Med Van", "Suresh Babu", "Courier Ops", "Cold-Chain Transit", "Central Pharmacy & Cold-Chain Hub", "North Outpatient & Emergency Wing", "Central Pharmacy & Cold-Chain Hub", "sample", _ts_days_ago(0, 17, 45)),
        ("AMB-003", biz_id, "AMB-103", "TN-38-HC-1083", "BLS Emergency", "Harishankar V", "Arun EMT", "Available", "Main Hospital Campus Bay 2", "Standby", "Main Hospital Campus", "sample", _ts_days_ago(0, 16, 20)),
        ("AMB-004", biz_id, "AMB-104", "TN-38-HC-1084", "Neonatal Transfer", "Manoj P", "NICU Team", "Dispatched", "Main Hospital Campus", "North Outpatient & Emergency Wing", "North Outpatient & Emergency Wing", "sample", _ts_days_ago(0, 18, 10)),
    ]
    conn.executemany(
        """
        INSERT INTO ambulances (ambulance_id, business_id, unit_code, vehicle_number, ambulance_type, driver_name, paramedic_name, status, current_location, destination, branch, data_source, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ambulances,
    )


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def rows_to_list(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]
