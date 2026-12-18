"""REST API request handlers, PLAS session authentication, CSV exports, and SSE broadcasting."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .db import (
    db_session,
    new_id,
    rows_to_list,
    today_iso,
    utc_now_iso,
)
from .engine import (
    build_analytics_payload,
    compute_product_predictions,
    sync_operational_alerts,
)
from .events import EVENT_BUS
from .plas import (
    AuthError,
    DEMO_DESK_CREDENTIALS,
    admin_rotate_password,
    authenticate_desk_user,
    change_own_password,
    hash_password,
    resolve_session_user,
    revoke_session,
    sanitize_user,
    validate_password_strength,
)
from .rbac import (
    DESK_DEFINITIONS,
    PermissionDeniedError,
    allowed_alert_record_types,
    has_permission,
    redact_customers,
    redact_orders,
    require_permission,
)

VALID_CUSTOMER_STATUSES = {"Lead", "Enquiry", "Active", "Follow-up Needed", "Closed"}
VALID_ORDER_STAGES = {"Placed", "Processing", "Dispatched", "In Transit", "Delivered"}
VALID_ATT_STATUSES = {"Present", "Late", "Checked Out", "Absent", "On Leave"}
VALID_AMBULANCE_STATUSES = {
    "Available",
    "Dispatched",
    "On Scene",
    "En Route to Hospital",
    "Cold-Chain Transit",
    "Maintenance",
}
VALID_DESK_ROLES = {"admin", "nurse", "pharmacy", "transport"}


def _scoped_alerts(conn: sqlite3.Connection, role: str) -> list[dict[str, Any]]:
    allowed = allowed_alert_record_types(role)
    return [a for a in sync_operational_alerts(conn) if a.get("record_type") in allowed]


class ApiError(Exception):
    def __init__(self, status: int, message: str, code: str = "bad_request") -> None:
        self.status = status
        self.message = message
        self.code = code
        super().__init__(message)


def _extract_token(headers: dict[str, str], query: dict[str, str]) -> str | None:
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip() or None
    return headers.get("x-session-token") or query.get("token") or None


def _log_activity(
    conn: sqlite3.Connection,
    user: dict[str, Any],
    *,
    action: str,
    record_type: str,
    record_id: str,
    summary: str,
    data_source: str = "live",
) -> None:
    conn.execute(
        """
        INSERT INTO activity_logs (activity_id, user_id, user_name, user_role, action, record_type, record_id, summary, timestamp, data_source)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            new_id("ACT"),
            user["user_id"],
            user["display_name"],
            user["desk_label"],
            action,
            record_type,
            record_id,
            summary,
            utc_now_iso(),
            data_source,
        ),
    )


def _parse_str(data: dict[str, Any], key: str, label: str, required: bool = True) -> str:
    val = str(data.get(key, "") or "").strip()
    if required and not val:
        raise ApiError(400, f"{label} is required.", "validation_error")
    return val


def _parse_int(
    data: dict[str, Any], key: str, label: str, *, min_val: int | None = None
) -> int:
    raw = data.get(key)
    if raw is None or raw == "":
        raise ApiError(400, f"{label} is required.", "validation_error")
    try:
        val = int(raw)
    except (TypeError, ValueError) as exc:
        raise ApiError(400, f"{label} must be a whole number.", "validation_error") from exc
    if min_val is not None and val < min_val:
        raise ApiError(400, f"{label} must be at least {min_val}.", "validation_error")
    return val


def _parse_float(
    data: dict[str, Any], key: str, label: str, *, default: float = 0.0, min_val: float = 0.0
) -> float:
    raw = data.get(key)
    if raw is None or raw == "":
        return default
    try:
        val = float(raw)
    except (TypeError, ValueError) as exc:
        raise ApiError(400, f"{label} must be numeric.", "validation_error") from exc
    if val < min_val:
        raise ApiError(400, f"{label} cannot be negative.", "validation_error")
    return val


def _validate_date(value: str, label: str) -> str:
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError as exc:
        raise ApiError(400, f"{label} must use YYYY-MM-DD format.", "validation_error") from exc
    return value


def _broadcast_change(event_name: str, summary: str, extra: dict[str, Any] | None = None) -> None:
    payload = {"summary": summary}
    if extra:
        payload.update(extra)
    EVENT_BUS.publish(event_name, payload)


def _format_business(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["branches"] = json.loads(d.pop("branches_json"))
    d["enabled_modules"] = json.loads(d.pop("enabled_modules_json"))
    return d


def handle_api_request(
    method: str,
    raw_path: str,
    body_bytes: bytes,
    headers: dict[str, str],
    db_path: Path | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """Dispatch API call and return (status_code, response_headers, body_bytes)."""
    parsed = urlparse(raw_path)
    path = parsed.path.rstrip("/") or "/"
    query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
    token = _extract_token(headers, query)

    body: dict[str, Any] = {}
    if body_bytes:
        try:
            body = json.loads(body_bytes.decode("utf-8"))
            if not isinstance(body, dict):
                raise ApiError(400, "JSON request body must be an object.")
        except json.JSONDecodeError as exc:
            return _json_response(400, {"error": f"Invalid JSON payload: {exc}", "code": "invalid_json"})

    try:
        if method == "GET" and path == "/api/health":
            return _json_response(
                200,
                {
                    "status": "ok",
                    "app": "Healthcare",
                    "auth": "PLAS",
                    "timestamp": utc_now_iso(),
                    "sse_clients": EVENT_BUS.subscriber_count(),
                },
            )

        with db_session(db_path) as conn:
            # --- PUBLIC PLAS LOGIN DESK ENDPOINTS ---
            if method == "GET" and path == "/api/auth/desks":
                biz = _format_business(conn.execute("SELECT * FROM businesses LIMIT 1").fetchone())
                user_rows = rows_to_list(
                    conn.execute(
                        "SELECT user_id, username, display_name, role, desk_label, department, locked_until, failed_attempts FROM users WHERE active = 1"
                    ).fetchall()
                )
                desk_cards = []
                for d in DESK_DEFINITIONS:
                    matching = [u for u in user_rows if u["role"] == d["role"]]
                    primary = matching[0] if matching else {}
                    desk_cards.append(
                        {
                            **d,
                            "accounts": matching,
                            "demo_hint": DEMO_DESK_CREDENTIALS.get(d["default_username"], ""),
                            "is_locked": bool(primary.get("locked_until")),
                        }
                    )
                return _json_response(
                    200,
                    {
                        "business_name": biz["name"],
                        "desks": desk_cards,
                    },
                )

            if method == "POST" and path == "/api/auth/login":
                username = _parse_str(body, "username", "Username")
                password = _parse_str(body, "password", "Password")
                desk = str(body.get("desk") or "").strip().lower() or None
                if desk and desk not in VALID_DESK_ROLES:
                    raise ApiError(400, f"Invalid login desk '{desk}'.")
                result = authenticate_desk_user(
                    conn, username=username, password=password, expected_desk=desk
                )
                return _json_response(200, result)

            if method == "POST" and path == "/api/auth/logout":
                revoke_session(conn, token)
                return _json_response(200, {"logged_out": True})

            # --- ALL PROTECTED ENDPOINTS REQUIRE ACTIVE PLAS SESSION ---
            active_user = resolve_session_user(conn, token)
            role = active_user["role"]

            # --- PLAS PASSWORD MANAGEMENT ---
            if method == "POST" and path == "/api/plas/change-password":
                current_pw = _parse_str(body, "current_password", "Current password")
                new_pw = _parse_str(body, "new_password", "New password")
                updated_user = change_own_password(
                    conn,
                    user_id=active_user["user_id"],
                    current_password=current_pw,
                    new_password=new_pw,
                )
                _log_activity(
                    conn,
                    active_user,
                    action="PLAS_PASSWORD_CHANGE",
                    record_type="plas",
                    record_id=active_user["user_id"],
                    summary=f"{active_user['username']} changed PLAS desk password",
                )
                return _json_response(200, {"user": updated_user, "message": "PLAS password updated securely."})

            if method == "POST" and path == "/api/plas/admin-rotate":
                require_permission(active_user, "plas:admin")
                target_uid = _parse_str(body, "target_user_id", "Target desk user")
                unlock_only = bool(body.get("unlock_only", False))
                force_rotate = bool(body.get("force_rotate", True))
                new_pw = str(body.get("new_password") or "").strip() or None
                rot = admin_rotate_password(
                    conn,
                    admin_user=active_user,
                    target_user_id=target_uid,
                    new_password=new_pw,
                    force_rotate=force_rotate,
                    unlock_only=unlock_only,
                )
                _log_activity(
                    conn,
                    active_user,
                    action="PLAS_ADMIN_ROTATE",
                    record_type="plas",
                    record_id=target_uid,
                    summary=f"PLAS {'unlock' if unlock_only else 'password rotation'} applied to {rot['user']['username']}",
                )
                return _json_response(200, rot)

            if method == "GET" and path == "/api/plas/logs":
                require_permission(active_user, "plas:admin")
                logs = rows_to_list(
                    conn.execute("SELECT * FROM plas_login_logs ORDER BY timestamp DESC LIMIT 50").fetchall()
                )
                return _json_response(200, {"logs": logs})

            # --- BOOTSTRAP ---
            if method == "GET" and path == "/api/bootstrap":
                alerts = _scoped_alerts(conn, role)
                biz = _format_business(conn.execute("SELECT * FROM businesses LIMIT 1").fetchone())
                users = (
                    [
                        sanitize_user(dict(r))
                        for r in conn.execute("SELECT * FROM users WHERE active = 1 ORDER BY role, display_name").fetchall()
                    ]
                    if has_permission(role, "users:view")
                    else []
                )
                full_analytics = build_analytics_payload(
                    conn,
                    branch=query.get("branch"),
                    category=query.get("category"),
                    date_from=query.get("date_from"),
                    date_to=query.get("date_to"),
                )
                analytics = (
                    full_analytics
                    if has_permission(role, "analytics:view")
                    else {
                        "generated_at": full_analytics["generated_at"],
                        "kpis": {},
                        "charts": {},
                        "data_provenance": full_analytics["data_provenance"],
                    }
                )
                logs = (
                    rows_to_list(
                        conn.execute("SELECT * FROM activity_logs ORDER BY timestamp DESC LIMIT 25").fetchall()
                    )
                    if has_permission(role, "activity:view")
                    else []
                )
                return _json_response(
                    200,
                    {
                        "active_user": active_user,
                        "users": users,
                        "desks": DESK_DEFINITIONS,
                        "business": biz,
                        "alerts": alerts,
                        "analytics": analytics,
                        "activity": logs,
                        "sse_clients": EVENT_BUS.subscriber_count(),
                    },
                )

            # --- BUSINESS SETUP ---
            if path == "/api/business":
                if method == "GET":
                    biz = _format_business(conn.execute("SELECT * FROM businesses LIMIT 1").fetchone())
                    return _json_response(200, {"business": biz})
                if method == "PUT":
                    require_permission(active_user, "business:edit")
                    biz_row = conn.execute("SELECT * FROM businesses LIMIT 1").fetchone()
                    name = _parse_str(body, "name", "Organization name")
                    industry = _parse_str(body, "industry", "Healthcare specialty")
                    location = _parse_str(body, "location", "Primary facility")
                    branches = body.get("branches") or json.loads(biz_row["branches_json"])
                    if not isinstance(branches, list) or not branches:
                        raise ApiError(400, "At least one healthcare campus/facility is required.")
                    branches_clean = [str(b).strip() for b in branches if str(b).strip()]
                    if location not in branches_clean:
                        branches_clean.insert(0, location)
                    modules = body.get("enabled_modules")
                    if not isinstance(modules, list) or not modules:
                        raise ApiError(400, "Select at least one operational module.")
                    now = utc_now_iso()
                    conn.execute(
                        """
                        UPDATE businesses
                        SET name = ?, industry = ?, location = ?, branches_json = ?, enabled_modules_json = ?, updated_at = ?
                        WHERE business_id = ?
                        """,
                        (
                            name,
                            industry,
                            location,
                            json.dumps(branches_clean),
                            json.dumps(modules),
                            now,
                            biz_row["business_id"],
                        ),
                    )
                    _log_activity(
                        conn,
                        active_user,
                        action="BUSINESS_UPDATE",
                        record_type="business",
                        record_id=biz_row["business_id"],
                        summary=f"Updated facility profile '{name}' & modules ({', '.join(modules)})",
                    )
                    updated = _format_business(conn.execute("SELECT * FROM businesses LIMIT 1").fetchone())
                    _broadcast_change("ops_update", f"Healthcare setup updated by {active_user['display_name']}")
                    return _json_response(200, {"business": updated})

            # --- USERS & DESK ACCOUNTS ---
            if path == "/api/users":
                if method == "GET":
                    require_permission(active_user, "users:view")
                    users = [
                        sanitize_user(dict(r))
                        for r in conn.execute("SELECT * FROM users WHERE active = 1 ORDER BY role, display_name").fetchall()
                    ]
                    return _json_response(200, {"users": users})
                if method == "POST":
                    require_permission(active_user, "users:manage")
                    username = _parse_str(body, "username", "Username").lower()
                    display_name = _parse_str(body, "display_name", "Display name")
                    user_role = _parse_str(body, "role", "Desk Role").lower()
                    if user_role not in VALID_DESK_ROLES:
                        raise ApiError(400, f"Desk role must be one of: {', '.join(sorted(VALID_DESK_ROLES))}.")
                    password = _parse_str(body, "password", "Initial PLAS Password")
                    strength = validate_password_strength(password)
                    if not strength["valid"]:
                        raise ApiError(400, f"PLAS password must include {', '.join(strength['missing'])}.")
                    department = _parse_str(body, "department", "Department")
                    email = _parse_str(body, "email", "Email")
                    if conn.execute("SELECT 1 FROM users WHERE LOWER(username) = ?", (username,)).fetchone():
                        raise ApiError(409, f"Username '{username}' already exists.", "duplicate_username")

                    biz = conn.execute("SELECT business_id FROM businesses LIMIT 1").fetchone()
                    uid = new_id("USR")
                    pw_hash, pw_salt = hash_password(password)
                    desk_label = f"{user_role.title()} Desk"
                    now = utc_now_iso()
                    conn.execute(
                        """
                        INSERT INTO users (
                            user_id, business_id, username, display_name, role, desk_label,
                            department, email, password_hash, password_salt, password_updated_at,
                            must_rotate, failed_attempts, locked_until, last_login_at, active
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, NULL, NULL, 1)
                        """,
                        (uid, biz["business_id"], username, display_name, user_role, desk_label, department, email, pw_hash, pw_salt, now),
                    )
                    _log_activity(
                        conn,
                        active_user,
                        action="USER_CREATE",
                        record_type="user",
                        record_id=uid,
                        summary=f"Created PLAS desk user {username} ({desk_label})",
                    )
                    created = sanitize_user(dict(conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()))
                    _broadcast_change("ops_update", f"Added {desk_label} user {display_name}")
                    return _json_response(201, {"user": created})

            # --- INVENTORY PRODUCTS ---
            if path == "/api/products":
                if method == "GET":
                    require_permission(active_user, "inventory:view")
                    where = ["1=1"]
                    params: list[Any] = []
                    if query.get("branch") and query["branch"] != "ALL":
                        where.append("branch = ?")
                        params.append(query["branch"])
                    if query.get("category") and query["category"] != "ALL":
                        where.append("category = ?")
                        params.append(query["category"])
                    if query.get("low_stock") == "1":
                        where.append("quantity < reorder_level")
                    if query.get("search"):
                        s = f"%{query['search'].strip()}%"
                        where.append("(name LIKE ? OR sku LIKE ? OR barcode LIKE ? OR category LIKE ?)")
                        params.extend([s, s, s, s])

                    prods = rows_to_list(
                        conn.execute(
                            f"SELECT * FROM products WHERE {' AND '.join(where)} ORDER BY (quantity < reorder_level) DESC, name ASC",
                            params,
                        ).fetchall()
                    )
                    preds = compute_product_predictions(conn)
                    for p in prods:
                        p["prediction"] = preds.get(p["product_id"], {})
                    return _json_response(200, {"products": prods})

                if method == "POST":
                    require_permission(active_user, "inventory:create")
                    sku = _parse_str(body, "sku", "SKU").upper()
                    name = _parse_str(body, "name", "Item name")
                    category = _parse_str(body, "category", "Category")
                    quantity = _parse_int(body, "quantity", "Initial quantity", min_val=0)
                    reorder_level = _parse_int(body, "reorder_level", "Reorder level", min_val=0)
                    unit_price = _parse_float(body, "unit_price", "Unit price", default=0.0, min_val=0.0)
                    biz = conn.execute("SELECT * FROM businesses LIMIT 1").fetchone()
                    branch = _parse_str(body, "branch", "Facility", required=False) or biz["location"]
                    barcode = _parse_str(body, "barcode", "Barcode", required=False) or f"890{abs(hash(sku)) % 1000000000:09d}"

                    if conn.execute("SELECT 1 FROM products WHERE sku = ?", (sku,)).fetchone():
                        raise ApiError(409, f"SKU '{sku}' already exists.", "duplicate_sku")

                    pid = new_id("PRD")
                    now = utc_now_iso()
                    conn.execute(
                        """
                        INSERT INTO products (product_id, business_id, sku, name, category, quantity, reorder_level, unit_price, branch, barcode, data_source, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'live', ?)
                        """,
                        (pid, biz["business_id"], sku, name, category, quantity, reorder_level, unit_price, branch, barcode, now),
                    )
                    if quantity > 0:
                        conn.execute(
                            """
                            INSERT INTO inventory_transactions (transaction_id, product_id, type, quantity, previous_qty, new_qty, note, timestamp, user_id, data_source)
                            VALUES (?, ?, 'stock_in', ?, 0, ?, 'Initial medical/pharmacy stock', ?, ?, 'live')
                            """,
                            (new_id("TX"), pid, quantity, quantity, now, active_user["user_id"]),
                        )
                    _log_activity(
                        conn,
                        active_user,
                        action="PRODUCT_CREATE",
                        record_type="product",
                        record_id=pid,
                        summary=f"Added SKU {sku} ({name}) with qty {quantity}",
                    )
                    alerts = _scoped_alerts(conn, role)
                    prod = dict(conn.execute("SELECT * FROM products WHERE product_id = ?", (pid,)).fetchone())
                    prod["prediction"] = compute_product_predictions(conn).get(pid, {})
                    _broadcast_change("ops_update", f"Added medical item {sku} ({name})")
                    return _json_response(201, {"product": prod, "alerts": alerts})

            if path.startswith("/api/products/"):
                pid = path.split("/")[-1]
                existing = conn.execute("SELECT * FROM products WHERE product_id = ?", (pid,)).fetchone()
                if existing is None:
                    raise ApiError(404, f"Product '{pid}' not found.", "not_found")
                if method == "PUT":
                    require_permission(active_user, "inventory:update")
                    name = _parse_str(body, "name", "Item name") if "name" in body else existing["name"]
                    category = _parse_str(body, "category", "Category") if "category" in body else existing["category"]
                    reorder_level = _parse_int(body, "reorder_level", "Reorder level", min_val=0) if "reorder_level" in body else int(existing["reorder_level"])
                    unit_price = _parse_float(body, "unit_price", "Unit price", default=float(existing["unit_price"]), min_val=0.0) if "unit_price" in body else float(existing["unit_price"])
                    branch = _parse_str(body, "branch", "Facility") if "branch" in body else existing["branch"]
                    now = utc_now_iso()
                    conn.execute(
                        """
                        UPDATE products
                        SET name = ?, category = ?, reorder_level = ?, unit_price = ?, branch = ?, data_source = 'live', updated_at = ?
                        WHERE product_id = ?
                        """,
                        (name, category, reorder_level, unit_price, branch, now, pid),
                    )
                    _log_activity(
                        conn,
                        active_user,
                        action="PRODUCT_UPDATE",
                        record_type="product",
                        record_id=pid,
                        summary=f"Updated {existing['sku']} (reorder threshold {reorder_level})",
                    )
                    alerts = _scoped_alerts(conn, role)
                    prod = dict(conn.execute("SELECT * FROM products WHERE product_id = ?", (pid,)).fetchone())
                    prod["prediction"] = compute_product_predictions(conn).get(pid, {})
                    _broadcast_change("ops_update", f"Updated product {existing['sku']}")
                    return _json_response(200, {"product": prod, "alerts": alerts})
                if method == "DELETE":
                    require_permission(active_user, "inventory:delete")
                    conn.execute("DELETE FROM products WHERE product_id = ?", (pid,))
                    _log_activity(
                        conn,
                        active_user,
                        action="PRODUCT_DELETE",
                        record_type="product",
                        record_id=pid,
                        summary=f"Removed product {existing['sku']} ({existing['name']})",
                    )
                    alerts = _scoped_alerts(conn, role)
                    _broadcast_change("ops_update", f"Deleted product {existing['sku']}")
                    return _json_response(200, {"deleted": pid, "alerts": alerts})

            # --- INVENTORY TRANSACTIONS ---
            if path == "/api/inventory/transactions":
                if method == "GET":
                    require_permission(active_user, "inventory:view")
                    where = ["1=1"]
                    params = []
                    if query.get("product_id"):
                        where.append("t.product_id = ?")
                        params.append(query["product_id"])
                    if query.get("type") and query["type"] != "ALL":
                        where.append("t.type = ?")
                        params.append(query["type"])
                    if query.get("branch") and query["branch"] != "ALL":
                        where.append("p.branch = ?")
                        params.append(query["branch"])
                    rows = rows_to_list(
                        conn.execute(
                            f"""
                            SELECT t.*, p.sku, p.name AS product_name, p.branch, u.display_name AS user_name
                            FROM inventory_transactions t
                            JOIN products p ON t.product_id = p.product_id
                            LEFT JOIN users u ON t.user_id = u.user_id
                            WHERE {' AND '.join(where)}
                            ORDER BY t.timestamp DESC
                            LIMIT 100
                            """,
                            params,
                        ).fetchall()
                    )
                    return _json_response(200, {"transactions": rows})

                if method == "POST":
                    require_permission(active_user, "inventory:transact")
                    tx_type = _parse_str(body, "type", "Transaction type")
                    if tx_type not in {"stock_in", "stock_out", "adjustment"}:
                        raise ApiError(400, "Transaction type must be stock_in, stock_out, or adjustment.")

                    lookup_pid = str(body.get("product_id") or "").strip()
                    lookup_code = str(body.get("code") or body.get("sku") or body.get("barcode") or "").strip()
                    prod = None
                    if lookup_pid:
                        prod = conn.execute("SELECT * FROM products WHERE product_id = ?", (lookup_pid,)).fetchone()
                    elif lookup_code:
                        prod = conn.execute(
                            "SELECT * FROM products WHERE UPPER(sku) = UPPER(?) OR barcode = ?",
                            (lookup_code, lookup_code),
                        ).fetchone()
                    if prod is None:
                        raise ApiError(404, "Matching item not found for the given ID, SKU, or barcode.", "not_found")

                    prev_qty = int(prod["quantity"])
                    note = _parse_str(body, "note", "Note", required=False) or f"Recorded {tx_type}"

                    if tx_type in {"stock_in", "stock_out"}:
                        qty = _parse_int(body, "quantity", "Quantity", min_val=1)
                        if tx_type == "stock_in":
                            new_qty = prev_qty + qty
                        else:
                            if qty > prev_qty:
                                raise ApiError(
                                    400,
                                    f"Insufficient stock for {prod['sku']}: available {prev_qty}, requested stock-out {qty}.",
                                    "insufficient_stock",
                                )
                            new_qty = prev_qty - qty
                    else:
                        if "new_quantity" in body and body["new_quantity"] is not None:
                            new_qty = _parse_int(body, "new_quantity", "Adjusted stock level", min_val=0)
                            qty = new_qty - prev_qty
                        else:
                            qty = _parse_int(body, "quantity", "Adjustment delta")
                            new_qty = prev_qty + qty
                            if new_qty < 0:
                                raise ApiError(
                                    400,
                                    f"Adjustment would result in negative stock ({new_qty}) for {prod['sku']}.",
                                    "invalid_adjustment",
                                )

                    now = utc_now_iso()
                    tx_id = new_id("TX")
                    data_source = str(body.get("data_source") or "live")
                    if data_source not in {"live", "simulated"}:
                        data_source = "live"

                    conn.execute(
                        "UPDATE products SET quantity = ?, data_source = ?, updated_at = ? WHERE product_id = ?",
                        (new_qty, data_source, now, prod["product_id"]),
                    )
                    conn.execute(
                        """
                        INSERT INTO inventory_transactions (transaction_id, product_id, type, quantity, previous_qty, new_qty, note, timestamp, user_id, data_source)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (tx_id, prod["product_id"], tx_type, qty, prev_qty, new_qty, note, now, active_user["user_id"], data_source),
                    )
                    _log_activity(
                        conn,
                        active_user,
                        action=tx_type.upper(),
                        record_type="product",
                        record_id=prod["product_id"],
                        summary=f"{tx_type} {qty} units on {prod['sku']} (Qty {prev_qty} -> {new_qty})",
                        data_source=data_source,
                    )
                    alerts = _scoped_alerts(conn, role)
                    updated_prod = dict(conn.execute("SELECT * FROM products WHERE product_id = ?", (prod["product_id"],)).fetchone())
                    updated_prod["prediction"] = compute_product_predictions(conn).get(prod["product_id"], {})
                    tx_row = dict(conn.execute("SELECT * FROM inventory_transactions WHERE transaction_id = ?", (tx_id,)).fetchone())
                    _broadcast_change("ops_update", f"Inventory {tx_type} on {prod['sku']} (now {new_qty})")
                    return _json_response(201, {"transaction": tx_row, "product": updated_prod, "alerts": alerts})

            # --- PATIENTS / REFERRALS CRM ---
            if path == "/api/customers":
                if method == "GET":
                    require_permission(active_user, "customers:view")
                    where = ["1=1"]
                    params = []
                    if query.get("branch") and query["branch"] != "ALL":
                        where.append("branch = ?")
                        params.append(query["branch"])
                    if query.get("status") and query["status"] != "ALL":
                        where.append("status = ?")
                        params.append(query["status"])
                    if query.get("search"):
                        s = f"%{query['search'].strip()}%"
                        where.append("(name LIKE ? OR company LIKE ? OR segment LIKE ?)")
                        params.extend([s, s, s])
                    customers = rows_to_list(
                        conn.execute(
                            f"SELECT * FROM customers WHERE {' AND '.join(where)} ORDER BY updated_at DESC",
                            params,
                        ).fetchall()
                    )
                    customers = redact_customers(customers, role)
                    interactions = rows_to_list(
                        conn.execute(
                            """
                            SELECT i.*, c.name AS customer_name, c.company, u.display_name AS user_name
                            FROM interactions i
                            JOIN customers c ON i.customer_id = c.customer_id
                            LEFT JOIN users u ON i.user_id = u.user_id
                            ORDER BY i.timestamp DESC
                            """
                        ).fetchall()
                    )
                    return _json_response(200, {"customers": customers, "interactions": interactions})

                if method == "POST":
                    require_permission(active_user, "customers:create")
                    name = _parse_str(body, "name", "Patient / Contact name")
                    company = _parse_str(body, "company", "Care Program / Clinic")
                    contact = _parse_str(body, "contact", "Care summary / role")
                    email = _parse_str(body, "email", "Email", required=False)
                    phone = _parse_str(body, "phone", "Phone", required=False)
                    status = _parse_str(body, "status", "Status", required=False) or "Lead"
                    if status not in VALID_CUSTOMER_STATUSES:
                        raise ApiError(400, f"Status must be one of: {', '.join(sorted(VALID_CUSTOMER_STATUSES))}.")
                    segment = _parse_str(body, "segment", "Care segment", required=False) or "Outpatient"
                    estimated_value = _parse_float(body, "estimated_value", "Estimated care value", default=0.0, min_val=0.0)
                    biz = conn.execute("SELECT business_id, location FROM businesses LIMIT 1").fetchone()
                    branch = _parse_str(body, "branch", "Facility", required=False) or biz["location"]

                    cid = new_id("CUS")
                    now = utc_now_iso()
                    conn.execute(
                        """
                        INSERT INTO customers (customer_id, business_id, name, company, contact, email, phone, status, segment, estimated_value, branch, data_source, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'live', ?)
                        """,
                        (cid, biz["business_id"], name, company, contact, email, phone, status, segment, estimated_value, branch, now),
                    )
                    _log_activity(
                        conn,
                        active_user,
                        action="CUSTOMER_CREATE",
                        record_type="customer",
                        record_id=cid,
                        summary=f"Registered care account {name} ({company}) — {status}",
                    )
                    alerts = _scoped_alerts(conn, role)
                    created = dict(conn.execute("SELECT * FROM customers WHERE customer_id = ?", (cid,)).fetchone())
                    _broadcast_change("ops_update", f"New care record {company} ({status})")
                    return _json_response(201, {"customer": redact_customers([created], role)[0], "alerts": alerts})

            if path.startswith("/api/customers/"):
                cid = path.split("/")[-1]
                existing = conn.execute("SELECT * FROM customers WHERE customer_id = ?", (cid,)).fetchone()
                if existing is None:
                    raise ApiError(404, f"Care record '{cid}' not found.", "not_found")
                if method == "PUT":
                    require_permission(active_user, "customers:update")
                    status = _parse_str(body, "status", "Status") if "status" in body else existing["status"]
                    if status not in VALID_CUSTOMER_STATUSES:
                        raise ApiError(400, f"Invalid care status '{status}'.")
                    name = _parse_str(body, "name", "Name") if "name" in body else existing["name"]
                    company = _parse_str(body, "company", "Care Program") if "company" in body else existing["company"]
                    contact = _parse_str(body, "contact", "Contact") if "contact" in body else existing["contact"]
                    email = str(body.get("email", existing["email"]) or "").strip()
                    phone = str(body.get("phone", existing["phone"]) or "").strip()
                    now = utc_now_iso()
                    conn.execute(
                        """
                        UPDATE customers
                        SET name = ?, company = ?, contact = ?, email = ?, phone = ?, status = ?, data_source = 'live', updated_at = ?
                        WHERE customer_id = ?
                        """,
                        (name, company, contact, email, phone, status, now, cid),
                    )
                    _log_activity(
                        conn,
                        active_user,
                        action="CUSTOMER_UPDATE",
                        record_type="customer",
                        record_id=cid,
                        summary=f"Updated {company} status -> {status}",
                    )
                    alerts = _scoped_alerts(conn, role)
                    updated = dict(conn.execute("SELECT * FROM customers WHERE customer_id = ?", (cid,)).fetchone())
                    _broadcast_change("ops_update", f"Updated care status for {company}: {status}")
                    return _json_response(200, {"customer": redact_customers([updated], role)[0], "alerts": alerts})
                if method == "DELETE":
                    require_permission(active_user, "customers:delete")
                    conn.execute("DELETE FROM customers WHERE customer_id = ?", (cid,))
                    _log_activity(
                        conn,
                        active_user,
                        action="CUSTOMER_DELETE",
                        record_type="customer",
                        record_id=cid,
                        summary=f"Removed care account {existing['company']}",
                    )
                    alerts = _scoped_alerts(conn, role)
                    _broadcast_change("ops_update", f"Removed care account {existing['company']}")
                    return _json_response(200, {"deleted": cid, "alerts": alerts})

            # --- INTERACTIONS & FOLLOW-UPS ---
            if path == "/api/interactions":
                if method == "POST":
                    require_permission(active_user, "customers:interact")
                    cid = _parse_str(body, "customer_id", "Patient / Account")
                    cust = conn.execute("SELECT * FROM customers WHERE customer_id = ?", (cid,)).fetchone()
                    if cust is None:
                        raise ApiError(404, f"Care record '{cid}' not found.", "not_found")
                    inter_type = _parse_str(body, "interaction_type", "Interaction type", required=False) or "Call"
                    note = _parse_str(body, "note", "Clinical / Care note")
                    follow_up_date = _parse_str(body, "follow_up_date", "Follow-up date", required=False)
                    if follow_up_date:
                        _validate_date(follow_up_date, "Follow-up date")
                    status = _parse_str(body, "status", "Follow-up status", required=False) or (
                        "Pending" if follow_up_date else "Completed"
                    )
                    if status not in {"Pending", "Completed", "Overdue"}:
                        raise ApiError(400, "Interaction status must be Pending, Completed, or Overdue.")

                    new_cust_status = str(body.get("customer_status") or "").strip()
                    if new_cust_status:
                        if new_cust_status not in VALID_CUSTOMER_STATUSES:
                            raise ApiError(400, f"Invalid care status '{new_cust_status}'.")
                    elif status == "Pending":
                        new_cust_status = "Follow-up Needed"
                    else:
                        new_cust_status = cust["status"]

                    iid = new_id("INT")
                    now = utc_now_iso()
                    data_source = str(body.get("data_source") or "live")
                    if data_source not in {"live", "simulated"}:
                        data_source = "live"

                    conn.execute(
                        """
                        INSERT INTO interactions (interaction_id, customer_id, interaction_type, note, follow_up_date, status, timestamp, user_id, data_source)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (iid, cid, inter_type, note, follow_up_date, status, now, active_user["user_id"], data_source),
                    )
                    conn.execute(
                        "UPDATE customers SET status = ?, updated_at = ?, data_source = ? WHERE customer_id = ?",
                        (new_cust_status, now, data_source, cid),
                    )
                    _log_activity(
                        conn,
                        active_user,
                        action="CUSTOMER_INTERACTION",
                        record_type="customer",
                        record_id=cid,
                        summary=f"Logged {inter_type} for {cust['company']} ({status})",
                        data_source=data_source,
                    )
                    alerts = _scoped_alerts(conn, role)
                    inter = dict(conn.execute("SELECT * FROM interactions WHERE interaction_id = ?", (iid,)).fetchone())
                    _broadcast_change("ops_update", f"Logged care follow-up for {cust['company']}")
                    return _json_response(201, {"interaction": inter, "alerts": alerts})

            if path.startswith("/api/interactions/"):
                iid = path.split("/")[-1]
                existing = conn.execute("SELECT * FROM interactions WHERE interaction_id = ?", (iid,)).fetchone()
                if existing is None:
                    raise ApiError(404, f"Interaction '{iid}' not found.", "not_found")
                if method == "PUT":
                    require_permission(active_user, "customers:interact")
                    status = _parse_str(body, "status", "Status")
                    if status not in {"Pending", "Completed", "Overdue"}:
                        raise ApiError(400, "Interaction status must be Pending, Completed, or Overdue.")
                    note = _parse_str(body, "note", "Note", required=False) or existing["note"]
                    conn.execute(
                        "UPDATE interactions SET status = ?, note = ?, data_source = 'live' WHERE interaction_id = ?",
                        (status, note, iid),
                    )
                    _log_activity(
                        conn,
                        active_user,
                        action="FOLLOWUP_UPDATE",
                        record_type="customer",
                        record_id=existing["customer_id"],
                        summary=f"Marked care follow-up {iid} as {status}",
                    )
                    alerts = _scoped_alerts(conn, role)
                    updated = dict(conn.execute("SELECT * FROM interactions WHERE interaction_id = ?", (iid,)).fetchone())
                    _broadcast_change("ops_update", f"Follow-up {iid} marked {status}")
                    return _json_response(200, {"interaction": updated, "alerts": alerts})

            # --- CLINICAL & OPS STAFF ATTENDANCE ---
            if path == "/api/employees":
                if method == "GET":
                    require_permission(active_user, "employees:view")
                    where = ["active = 1"]
                    params = []
                    if query.get("branch") and query["branch"] != "ALL":
                        where.append("branch = ?")
                        params.append(query["branch"])
                    if query.get("department") and query["department"] != "ALL":
                        where.append("department = ?")
                        params.append(query["department"])
                    emps = rows_to_list(
                        conn.execute(
                            f"SELECT * FROM employees WHERE {' AND '.join(where)} ORDER BY emp_code ASC",
                            params,
                        ).fetchall()
                    )
                    return _json_response(200, {"employees": emps})

                if method == "POST":
                    require_permission(active_user, "employees:create")
                    emp_code = _parse_str(body, "emp_code", "Staff ID").upper()
                    name = _parse_str(body, "name", "Staff name")
                    department = _parse_str(body, "department", "Department")
                    role_title = _parse_str(body, "role_title", "Role title", required=False) or "Clinical Staff"
                    biz = conn.execute("SELECT business_id, location FROM businesses LIMIT 1").fetchone()
                    branch = _parse_str(body, "branch", "Facility", required=False) or biz["location"]
                    shift_start = _parse_str(body, "shift_start", "Shift start", required=False) or "08:00"

                    if conn.execute("SELECT 1 FROM employees WHERE emp_code = ?", (emp_code,)).fetchone():
                        raise ApiError(409, f"Staff ID '{emp_code}' already exists.", "duplicate_employee")
                    eid = new_id("EMP")
                    conn.execute(
                        """
                        INSERT INTO employees (employee_id, business_id, emp_code, name, department, role_title, branch, shift_start, active, data_source)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 'live')
                        """,
                        (eid, biz["business_id"], emp_code, name, department, role_title, branch, shift_start),
                    )
                    _log_activity(
                        conn,
                        active_user,
                        action="EMPLOYEE_CREATE",
                        record_type="employee",
                        record_id=eid,
                        summary=f"Registered staff {emp_code} ({name}, {department})",
                    )
                    alerts = _scoped_alerts(conn, role)
                    created = dict(conn.execute("SELECT * FROM employees WHERE employee_id = ?", (eid,)).fetchone())
                    _broadcast_change("ops_update", f"Registered staff {emp_code} ({name})")
                    return _json_response(201, {"employee": created, "alerts": alerts})

            if method == "GET" and path == "/api/attendance":
                require_permission(active_user, "employees:view")
                target_date = _validate_date(query.get("date") or today_iso(), "Date")
                branch_filter = query.get("branch") or "ALL"
                dept_filter = query.get("department") or "ALL"

                emps = rows_to_list(
                    conn.execute(
                        """
                        SELECT * FROM employees
                        WHERE active = 1
                          AND (? = 'ALL' OR branch = ?)
                          AND (? = 'ALL' OR department = ?)
                        ORDER BY emp_code ASC
                        """,
                        (branch_filter, branch_filter, dept_filter, dept_filter),
                    ).fetchall()
                )
                att_map = {
                    r["employee_id"]: dict(r)
                    for r in conn.execute(
                        "SELECT * FROM attendance WHERE date = ?", (target_date,)
                    ).fetchall()
                }
                records = []
                summary = {"total": len(emps), "present": 0, "late": 0, "checked_out": 0, "absent": 0, "missing": 0}
                for e in emps:
                    rec = att_map.get(e["employee_id"])
                    if rec:
                        st = rec["status"]
                        if st == "Present":
                            summary["present"] += 1
                        elif st == "Late":
                            summary["late"] += 1
                        elif st == "Checked Out":
                            summary["checked_out"] += 1
                        else:
                            summary["absent"] += 1
                        records.append({**e, **rec})
                    else:
                        summary["missing"] += 1
                        records.append(
                            {
                                **e,
                                "attendance_id": None,
                                "date": target_date,
                                "check_in": None,
                                "check_out": None,
                                "status": "Missing",
                                "corrected_by": None,
                                "correction_reason": None,
                                "updated_at": None,
                            }
                        )

                audits = []
                audits_restricted = not has_permission(role, "employees:audit_view")
                if not audits_restricted:
                    audits = rows_to_list(
                        conn.execute(
                            """
                            SELECT a.*, e.emp_code, e.name AS employee_name, u.display_name AS changed_by_name
                            FROM attendance_audits a
                            JOIN employees e ON a.employee_id = e.employee_id
                            LEFT JOIN users u ON a.changed_by = u.user_id
                            ORDER BY a.timestamp DESC
                            LIMIT 50
                            """
                        ).fetchall()
                    )

                return _json_response(
                    200,
                    {
                        "date": target_date,
                        "summary": summary,
                        "records": records,
                        "audits": audits,
                        "audits_restricted": audits_restricted,
                    },
                )

            if method == "POST" and path == "/api/attendance/checkin":
                require_permission(active_user, "employees:checkin")
                eid = _parse_str(body, "employee_id", "Staff member")
                emp = conn.execute("SELECT * FROM employees WHERE employee_id = ?", (eid,)).fetchone()
                if emp is None:
                    raise ApiError(404, f"Staff member '{eid}' not found.", "not_found")
                target_date = _validate_date(str(body.get("date") or today_iso()), "Date")
                action_mode = str(body.get("action") or "check_in").strip()
                now_hm = datetime.now().strftime("%H:%M")
                now = utc_now_iso()
                data_source = str(body.get("data_source") or "live")
                if data_source not in {"live", "simulated"}:
                    data_source = "live"

                existing = conn.execute(
                    "SELECT * FROM attendance WHERE employee_id = ? AND date = ?",
                    (eid, target_date),
                ).fetchone()

                if action_mode == "check_out":
                    if existing is None or not existing["check_in"]:
                        raise ApiError(400, f"{emp['name']} must check in before checking out.")
                    check_out_time = str(body.get("check_out") or now_hm).strip()
                    conn.execute(
                        "UPDATE attendance SET check_out = ?, status = 'Checked Out', updated_at = ?, data_source = ? WHERE attendance_id = ?",
                        (check_out_time, now, data_source, existing["attendance_id"]),
                    )
                    att_id = existing["attendance_id"]
                    summary_txt = f"Checked out {emp['emp_code']} ({emp['name']}) at {check_out_time}"
                else:
                    status = str(body.get("status") or "").strip()
                    check_in_time = str(body.get("check_in") or now_hm).strip()
                    if not status:
                        status = "Late" if check_in_time > str(emp["shift_start"]) else "Present"
                    if status not in VALID_ATT_STATUSES:
                        raise ApiError(400, f"Status must be one of: {', '.join(sorted(VALID_ATT_STATUSES))}.")
                    if status in {"Absent", "On Leave"}:
                        check_in_time = None

                    if existing is None:
                        att_id = new_id("ATT")
                        conn.execute(
                            """
                            INSERT INTO attendance (attendance_id, employee_id, date, check_in, check_out, status, updated_at, data_source)
                            VALUES (?, ?, ?, ?, NULL, ?, ?, ?)
                            """,
                            (att_id, eid, target_date, check_in_time, status, now, data_source),
                        )
                    else:
                        att_id = existing["attendance_id"]
                        conn.execute(
                            """
                            UPDATE attendance SET check_in = ?, status = ?, updated_at = ?, data_source = ?
                            WHERE attendance_id = ?
                            """,
                            (check_in_time, status, now, data_source, att_id),
                        )
                    summary_txt = f"Logged {status} for {emp['emp_code']} ({emp['name']}) on {target_date}"

                _log_activity(
                    conn,
                    active_user,
                    action="ATTENDANCE_LOG",
                    record_type="employee",
                    record_id=eid,
                    summary=summary_txt,
                    data_source=data_source,
                )
                alerts = _scoped_alerts(conn, role)
                att_rec = dict(conn.execute("SELECT * FROM attendance WHERE attendance_id = ?", (att_id,)).fetchone())
                _broadcast_change("ops_update", summary_txt)
                return _json_response(200, {"attendance": att_rec, "alerts": alerts})

            if method == "POST" and path == "/api/attendance/correct":
                require_permission(active_user, "employees:correct_attendance")
                eid = _parse_str(body, "employee_id", "Staff member")
                emp = conn.execute("SELECT * FROM employees WHERE employee_id = ?", (eid,)).fetchone()
                if emp is None:
                    raise ApiError(404, f"Staff member '{eid}' not found.", "not_found")
                target_date = _validate_date(str(body.get("date") or today_iso()), "Date")
                new_status = _parse_str(body, "status", "Corrected status")
                if new_status not in VALID_ATT_STATUSES:
                    raise ApiError(400, f"Status must be one of: {', '.join(sorted(VALID_ATT_STATUSES))}.")
                reason = _parse_str(body, "reason", "Audit correction reason")
                new_in = str(body.get("check_in") or "").strip() or None
                new_out = str(body.get("check_out") or "").strip() or None
                now = utc_now_iso()

                existing = conn.execute(
                    "SELECT * FROM attendance WHERE employee_id = ? AND date = ?",
                    (eid, target_date),
                ).fetchone()
                if existing is None:
                    att_id = new_id("ATT")
                    old_status, old_in, old_out = "Missing", None, None
                    conn.execute(
                        """
                        INSERT INTO attendance (attendance_id, employee_id, date, check_in, check_out, status, corrected_by, correction_reason, updated_at, data_source)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'live')
                        """,
                        (att_id, eid, target_date, new_in, new_out, new_status, active_user["user_id"], reason, now),
                    )
                else:
                    att_id = existing["attendance_id"]
                    old_status = existing["status"]
                    old_in = existing["check_in"]
                    old_out = existing["check_out"]
                    conn.execute(
                        """
                        UPDATE attendance
                        SET check_in = ?, check_out = ?, status = ?, corrected_by = ?, correction_reason = ?, updated_at = ?, data_source = 'live'
                        WHERE attendance_id = ?
                        """,
                        (new_in, new_out, new_status, active_user["user_id"], reason, now, att_id),
                    )

                audit_id = new_id("AUD")
                conn.execute(
                    """
                    INSERT INTO attendance_audits (audit_id, attendance_id, employee_id, changed_by, old_status, new_status, old_check_in, new_check_in, old_check_out, new_check_out, reason, timestamp)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (audit_id, att_id, eid, active_user["user_id"], old_status, new_status, old_in, new_in, old_out, new_out, reason, now),
                )
                _log_activity(
                    conn,
                    active_user,
                    action="ATTENDANCE_CORRECT",
                    record_type="attendance",
                    record_id=att_id,
                    summary=f"Audited {emp['emp_code']} ({target_date}): {old_status} -> {new_status} ({reason})",
                )
                alerts = _scoped_alerts(conn, role)
                audit_row = dict(conn.execute("SELECT * FROM attendance_audits WHERE audit_id = ?", (audit_id,)).fetchone())
                _broadcast_change("ops_update", f"Shift attendance corrected for {emp['name']} (audited)")
                return _json_response(200, {"audit": audit_row, "alerts": alerts})

            # --- AMBULANCE FLEET DETAILS (TRANSPORT & ADMIN) ---
            if path == "/api/ambulances":
                if method == "GET":
                    require_permission(active_user, "ambulances:view")
                    where = ["1=1"]
                    params = []
                    if query.get("branch") and query["branch"] != "ALL":
                        where.append("branch = ?")
                        params.append(query["branch"])
                    if query.get("status") and query["status"] != "ALL":
                        where.append("status = ?")
                        params.append(query["status"])
                    if query.get("search"):
                        s = f"%{query['search'].strip()}%"
                        where.append("(unit_code LIKE ? OR vehicle_number LIKE ? OR driver_name LIKE ? OR current_location LIKE ? OR destination LIKE ?)")
                        params.extend([s, s, s, s, s])
                    ambulances = rows_to_list(
                        conn.execute(
                            f"SELECT * FROM ambulances WHERE {' AND '.join(where)} ORDER BY unit_code ASC",
                            params,
                        ).fetchall()
                    )
                    return _json_response(200, {"ambulances": ambulances})

                if method == "POST":
                    require_permission(active_user, "ambulances:create")
                    unit_code = _parse_str(body, "unit_code", "Ambulance unit code").upper()
                    vehicle_number = _parse_str(body, "vehicle_number", "Vehicle registration").upper()
                    ambulance_type = _parse_str(body, "ambulance_type", "Ambulance type", required=False) or "ALS ICU Ambulance"
                    driver_name = _parse_str(body, "driver_name", "Driver name")
                    paramedic_name = _parse_str(body, "paramedic_name", "Paramedic / Crew", required=False)
                    status = _parse_str(body, "status", "Status", required=False) or "Available"
                    if status not in VALID_AMBULANCE_STATUSES:
                        raise ApiError(400, f"Ambulance status must be one of: {', '.join(sorted(VALID_AMBULANCE_STATUSES))}.")
                    current_location = _parse_str(body, "current_location", "Current location")
                    destination = _parse_str(body, "destination", "Destination", required=False) or "Standby"
                    biz = conn.execute("SELECT business_id, location FROM businesses LIMIT 1").fetchone()
                    branch = _parse_str(body, "branch", "Campus", required=False) or biz["location"]
                    if conn.execute("SELECT 1 FROM ambulances WHERE unit_code = ?", (unit_code,)).fetchone():
                        raise ApiError(409, f"Ambulance unit '{unit_code}' already exists.", "duplicate_ambulance")

                    aid = new_id("AMB")
                    now = utc_now_iso()
                    conn.execute(
                        """
                        INSERT INTO ambulances (ambulance_id, business_id, unit_code, vehicle_number, ambulance_type, driver_name, paramedic_name, status, current_location, destination, branch, data_source, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'live', ?)
                        """,
                        (aid, biz["business_id"], unit_code, vehicle_number, ambulance_type, driver_name, paramedic_name, status, current_location, destination, branch, now),
                    )
                    _log_activity(
                        conn,
                        active_user,
                        action="AMBULANCE_CREATE",
                        record_type="ambulance",
                        record_id=aid,
                        summary=f"Registered {unit_code} ({vehicle_number}, {ambulance_type}) — {status}",
                    )
                    created = dict(conn.execute("SELECT * FROM ambulances WHERE ambulance_id = ?", (aid,)).fetchone())
                    _broadcast_change("ops_update", f"Added ambulance {unit_code} ({status})")
                    return _json_response(201, {"ambulance": created})

            if path.startswith("/api/ambulances/"):
                aid = path.split("/")[-1]
                existing = conn.execute("SELECT * FROM ambulances WHERE ambulance_id = ?", (aid,)).fetchone()
                if existing is None:
                    raise ApiError(404, f"Ambulance '{aid}' not found.", "not_found")
                if method == "PUT":
                    require_permission(active_user, "ambulances:update")
                    status = _parse_str(body, "status", "Ambulance status") if "status" in body else existing["status"]
                    if status not in VALID_AMBULANCE_STATUSES:
                        raise ApiError(400, f"Invalid ambulance status '{status}'.")
                    current_location = _parse_str(body, "current_location", "Current location") if "current_location" in body else existing["current_location"]
                    destination = str(body.get("destination", existing["destination"]) or "").strip()
                    driver_name = _parse_str(body, "driver_name", "Driver name") if "driver_name" in body else existing["driver_name"]
                    paramedic_name = str(body.get("paramedic_name", existing["paramedic_name"]) or "").strip()
                    now = utc_now_iso()
                    conn.execute(
                        """
                        UPDATE ambulances
                        SET status = ?, current_location = ?, destination = ?, driver_name = ?, paramedic_name = ?, data_source = 'live', updated_at = ?
                        WHERE ambulance_id = ?
                        """,
                        (status, current_location, destination, driver_name, paramedic_name, now, aid),
                    )
                    _log_activity(
                        conn,
                        active_user,
                        action="AMBULANCE_UPDATE",
                        record_type="ambulance",
                        record_id=aid,
                        summary=f"Ambulance {existing['unit_code']} -> {status} ({current_location} -> {destination})",
                    )
                    updated = dict(conn.execute("SELECT * FROM ambulances WHERE ambulance_id = ?", (aid,)).fetchone())
                    _broadcast_change("ops_update", f"Ambulance {existing['unit_code']} -> {status}")
                    return _json_response(200, {"ambulance": updated})

            # --- PHARMACY & TRANSPORT SUPPLY CHAIN ORDERS ---
            if path == "/api/orders":
                if method == "GET":
                    require_permission(active_user, "orders:view")
                    where = ["1=1"]
                    params = []
                    if query.get("branch") and query["branch"] != "ALL":
                        where.append("o.branch = ?")
                        params.append(query["branch"])
                    if query.get("status") and query["status"] != "ALL":
                        if query["status"] == "Delayed":
                            where.append("(o.is_delayed = 1 OR (o.status != 'Delivered' AND o.expected_delivery < ?))")
                            params.append(today_iso())
                        else:
                            where.append("o.status = ?")
                            params.append(query["status"])
                    if query.get("search"):
                        s = f"%{query['search'].strip()}%"
                        where.append("(o.order_id LIKE ? OR o.supplier_name LIKE ? OR o.item_summary LIKE ?)")
                        params.extend([s, s, s])

                    orders = rows_to_list(
                        conn.execute(
                            f"""
                            SELECT o.*, u.display_name AS responsible_name, p.sku AS linked_sku
                            FROM orders o
                            LEFT JOIN users u ON o.responsible_user_id = u.user_id
                            LEFT JOIN products p ON o.product_id = p.product_id
                            WHERE {' AND '.join(where)}
                            ORDER BY o.is_delayed DESC, o.expected_delivery ASC
                            """,
                            params,
                        ).fetchall()
                    )
                    return _json_response(200, {"orders": redact_orders(orders, role)})

                if method == "POST":
                    require_permission(active_user, "orders:create")
                    supplier_name = _parse_str(body, "supplier_name", "Supplier / Carrier name")
                    item_summary = _parse_str(body, "item_summary", "Item summary")
                    quantity = _parse_int(body, "quantity", "Order quantity", min_val=1)
                    expected_delivery = _validate_date(
                        _parse_str(body, "expected_delivery", "Expected delivery date"),
                        "Expected delivery date",
                    )
                    status = _parse_str(body, "status", "Order stage", required=False) or "Placed"
                    if status not in VALID_ORDER_STAGES:
                        raise ApiError(400, f"Stage must be one of: {', '.join(sorted(VALID_ORDER_STAGES))}.")
                    product_id = str(body.get("product_id") or "").strip() or None
                    order_value = _parse_float(body, "order_value", "Order value", default=0.0, min_val=0.0)
                    biz = conn.execute("SELECT business_id, location FROM businesses LIMIT 1").fetchone()
                    branch = _parse_str(body, "branch", "Facility", required=False) or biz["location"]
                    resp_uid = str(body.get("responsible_user_id") or active_user["user_id"]).strip()

                    oid = new_id("ORD")
                    sup_id = f"SUP-{abs(hash(supplier_name)) % 90 + 10}"
                    is_delayed = 1 if (status != "Delivered" and expected_delivery < today_iso()) else 0
                    now = utc_now_iso()
                    conn.execute(
                        """
                        INSERT INTO orders (order_id, business_id, supplier_id, supplier_name, product_id, item_summary, quantity, order_value, status, expected_delivery, is_delayed, responsible_user_id, branch, updated_at, data_source)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'live')
                        """,
                        (oid, biz["business_id"], sup_id, supplier_name, product_id, item_summary, quantity, order_value, status, expected_delivery, is_delayed, resp_uid, branch, now),
                    )
                    _log_activity(
                        conn,
                        active_user,
                        action="ORDER_CREATE",
                        record_type="order",
                        record_id=oid,
                        summary=f"Created dispatch {oid} from {supplier_name} ({status}, due {expected_delivery})",
                    )
                    alerts = _scoped_alerts(conn, role)
                    created = dict(conn.execute("SELECT * FROM orders WHERE order_id = ?", (oid,)).fetchone())
                    _broadcast_change("ops_update", f"Created medical dispatch {oid} ({supplier_name})")
                    return _json_response(201, {"order": redact_orders([created], role)[0], "alerts": alerts})

            if path.startswith("/api/orders/"):
                oid = path.split("/")[-1]
                existing = conn.execute("SELECT * FROM orders WHERE order_id = ?", (oid,)).fetchone()
                if existing is None:
                    raise ApiError(404, f"Order '{oid}' not found.", "not_found")
                if method == "PUT":
                    require_permission(active_user, "orders:update")
                    status = _parse_str(body, "status", "Order stage") if "status" in body else existing["status"]
                    if status not in VALID_ORDER_STAGES:
                        raise ApiError(400, f"Stage must be one of: {', '.join(sorted(VALID_ORDER_STAGES))}.")
                    expected_delivery = (
                        _validate_date(_parse_str(body, "expected_delivery", "Expected delivery"), "Expected delivery")
                        if "expected_delivery" in body and body["expected_delivery"]
                        else existing["expected_delivery"]
                    )
                    data_source = str(body.get("data_source") or "live")
                    if data_source not in {"live", "simulated"}:
                        data_source = "live"
                    is_delayed = 1 if (status != "Delivered" and expected_delivery < today_iso()) else 0
                    now = utc_now_iso()
                    conn.execute(
                        """
                        UPDATE orders
                        SET status = ?, expected_delivery = ?, is_delayed = ?, updated_at = ?, data_source = ?
                        WHERE order_id = ?
                        """,
                        (status, expected_delivery, is_delayed, now, data_source, oid),
                    )
                    _log_activity(
                        conn,
                        active_user,
                        action="ORDER_STATUS",
                        record_type="order",
                        record_id=oid,
                        summary=f"Dispatch {oid} moved to '{status}' (expected {expected_delivery})",
                        data_source=data_source,
                    )

                    restocked_msg = ""
                    if (
                        body.get("auto_restock")
                        and status == "Delivered"
                        and existing["status"] != "Delivered"
                        and existing["product_id"]
                    ):
                        prod = conn.execute(
                            "SELECT * FROM products WHERE product_id = ?",
                            (existing["product_id"],),
                        ).fetchone()
                        if prod is not None:
                            prev_q = int(prod["quantity"])
                            add_q = int(existing["quantity"])
                            new_q = prev_q + add_q
                            conn.execute(
                                "UPDATE products SET quantity = ?, updated_at = ?, data_source = 'live' WHERE product_id = ?",
                                (new_q, now, prod["product_id"]),
                            )
                            conn.execute(
                                """
                                INSERT INTO inventory_transactions (transaction_id, product_id, type, quantity, previous_qty, new_qty, note, timestamp, user_id, data_source)
                                VALUES (?, ?, 'stock_in', ?, ?, ?, ?, ?, ?, 'live')
                                """,
                                (new_id("TX"), prod["product_id"], add_q, prev_q, new_q, f"Auto-received from {oid}", now, active_user["user_id"]),
                            )
                            restocked_msg = f" & restocked +{add_q} {prod['sku']}"

                    alerts = _scoped_alerts(conn, role)
                    updated = dict(conn.execute("SELECT * FROM orders WHERE order_id = ?", (oid,)).fetchone())
                    _broadcast_change("ops_update", f"Order {oid} -> {status}{restocked_msg}")
                    return _json_response(200, {"order": redact_orders([updated], role)[0], "alerts": alerts})

            # --- ALERTS & ANALYTICS & ACTIVITY ---
            if method == "GET" and path == "/api/alerts":
                return _json_response(200, {"alerts": _scoped_alerts(conn, role)})

            if method == "POST" and path.startswith("/api/alerts/") and path.endswith("/ack"):
                require_permission(active_user, "alerts:manage")
                aid = path.split("/")[-2]
                alert = conn.execute("SELECT * FROM alerts WHERE alert_id = ?", (aid,)).fetchone()
                if alert is None:
                    raise ApiError(404, f"Alert '{aid}' not found.", "not_found")
                if alert["record_type"] not in allowed_alert_record_types(role):
                    raise PermissionDeniedError(f"alerts:ack:{alert['record_type']}", role)
                if alert["status"] == "active":
                    conn.execute(
                        "UPDATE alerts SET status = 'acknowledged', updated_at = ? WHERE alert_id = ?",
                        (utc_now_iso(), aid),
                    )
                    _log_activity(
                        conn,
                        active_user,
                        action="ALERT_ACK",
                        record_type="alert",
                        record_id=aid,
                        summary=f"Acknowledged alert: {alert['title']}",
                    )
                alerts = _scoped_alerts(conn, role)
                _broadcast_change("ops_update", f"Alert {aid} acknowledged")
                return _json_response(200, {"alerts": alerts})

            if method == "GET" and path == "/api/activity":
                require_permission(active_user, "activity:view")
                limit = min(int(query.get("limit", "40")), 200)
                rows = rows_to_list(
                    conn.execute(
                        "SELECT * FROM activity_logs ORDER BY timestamp DESC LIMIT ?",
                        (limit,),
                    ).fetchall()
                )
                return _json_response(200, {"activity": rows})

            if method == "GET" and path == "/api/analytics":
                require_permission(active_user, "analytics:view")
                sync_operational_alerts(conn)
                payload = build_analytics_payload(
                    conn,
                    branch=query.get("branch"),
                    category=query.get("category"),
                    date_from=query.get("date_from"),
                    date_to=query.get("date_to"),
                )
                return _json_response(200, payload)

            # --- CSV EXPORT (WITH RBAC) ---
            if method == "GET" and path.startswith("/api/export/"):
                dataset = path.split("/")[-1]
                require_permission(active_user, "reports:export")
                if dataset in {"customers", "attendance", "orders"}:
                    require_permission(active_user, "reports:export_sensitive")

                buf = io.StringIO()
                writer = csv.writer(buf)
                if dataset == "inventory":
                    rows = conn.execute("SELECT product_id, sku, name, category, quantity, reorder_level, unit_price, branch, barcode, data_source, updated_at FROM products ORDER BY name").fetchall()
                    writer.writerow(["product_id", "sku", "name", "category", "quantity", "reorder_level", "unit_price", "branch", "barcode", "data_source", "updated_at"])
                elif dataset == "transactions":
                    rows = conn.execute("SELECT t.transaction_id, p.sku, p.name, t.type, t.quantity, t.previous_qty, t.new_qty, t.note, t.timestamp, t.data_source FROM inventory_transactions t JOIN products p ON t.product_id = p.product_id ORDER BY t.timestamp DESC").fetchall()
                    writer.writerow(["transaction_id", "sku", "product_name", "type", "quantity", "previous_qty", "new_qty", "note", "timestamp", "data_source"])
                elif dataset == "customers":
                    rows = conn.execute("SELECT customer_id, name, company, contact, email, phone, status, segment, estimated_value, branch, data_source, updated_at FROM customers ORDER BY updated_at DESC").fetchall()
                    writer.writerow(["customer_id", "name", "company", "contact", "email", "phone", "status", "segment", "estimated_value", "branch", "data_source", "updated_at"])
                elif dataset == "attendance":
                    rows = conn.execute("SELECT a.attendance_id, e.emp_code, e.name, e.department, a.date, a.check_in, a.check_out, a.status, a.correction_reason, a.data_source FROM attendance a JOIN employees e ON a.employee_id = e.employee_id ORDER BY a.date DESC, e.emp_code").fetchall()
                    writer.writerow(["attendance_id", "emp_code", "employee_name", "department", "date", "check_in", "check_out", "status", "correction_reason", "data_source"])
                elif dataset == "orders":
                    rows = conn.execute("SELECT order_id, supplier_name, item_summary, quantity, order_value, status, expected_delivery, is_delayed, branch, updated_at, data_source FROM orders ORDER BY expected_delivery ASC").fetchall()
                    writer.writerow(["order_id", "supplier_name", "item_summary", "quantity", "order_value", "status", "expected_delivery", "is_delayed", "branch", "updated_at", "data_source"])
                elif dataset == "activity":
                    rows = conn.execute("SELECT activity_id, user_name, user_role, action, record_type, record_id, summary, timestamp, data_source FROM activity_logs ORDER BY timestamp DESC").fetchall()
                    writer.writerow(["activity_id", "user_name", "user_role", "action", "record_type", "record_id", "summary", "timestamp", "data_source"])
                else:
                    raise ApiError(404, f"Unknown export dataset '{dataset}'.")

                for r in rows:
                    writer.writerow(list(r))
                csv_bytes = buf.getvalue().encode("utf-8")
                return (
                    200,
                    {
                        "Content-Type": "text/csv; charset=utf-8",
                        "Content-Disposition": f'attachment; filename="healthcare_{dataset}_{today_iso()}.csv"',
                        "Cache-Control": "no-store",
                    },
                    csv_bytes,
                )

            # --- DEMO SIMULATION & RESET ---
            if method == "POST" and path == "/api/simulate":
                require_permission(active_user, "simulate:event")
                scenario = str(body.get("scenario") or "stock_spike").strip()
                now = utc_now_iso()
                msg = ""
                if scenario == "stock_spike":
                    prod = conn.execute("SELECT * FROM products WHERE quantity >= 20 ORDER BY quantity DESC LIMIT 1").fetchone()
                    if prod is None:
                        prod = conn.execute("SELECT * FROM products ORDER BY quantity DESC LIMIT 1").fetchone()
                    if prod is None or int(prod["quantity"]) == 0:
                        raise ApiError(400, "No medical stock available to simulate ward issue.")
                    take = max(min(int(prod["quantity"]) - max(int(prod["reorder_level"]) - 3, 0), int(prod["quantity"])), 1)
                    new_q = int(prod["quantity"]) - take
                    conn.execute("UPDATE products SET quantity = ?, data_source = 'simulated', updated_at = ? WHERE product_id = ?", (new_q, now, prod["product_id"]))
                    conn.execute(
                        """
                        INSERT INTO inventory_transactions (transaction_id, product_id, type, quantity, previous_qty, new_qty, note, timestamp, user_id, data_source)
                        VALUES (?, ?, 'stock_out', ?, ?, ?, 'Simulated emergency ward stock-out', ?, ?, 'simulated')
                        """,
                        (new_id("TX"), prod["product_id"], take, int(prod["quantity"]), new_q, now, active_user["user_id"]),
                    )
                    msg = f"[SIMULATED] Issued {take} units of {prod['sku']} (Qty -> {new_q})"
                    _log_activity(conn, active_user, action="SIMULATED_STOCK_OUT", record_type="product", record_id=prod["product_id"], summary=msg, data_source="simulated")
                elif scenario == "checkin_missing":
                    missing_emp = conn.execute(
                        "SELECT * FROM employees WHERE active = 1 AND employee_id NOT IN (SELECT employee_id FROM attendance WHERE date = ?) LIMIT 1",
                        (today_iso(),),
                    ).fetchone()
                    if missing_emp is None:
                        raise ApiError(400, "All active clinical/transport staff already logged attendance today.")
                    hm = datetime.now().strftime("%H:%M")
                    conn.execute(
                        """
                        INSERT INTO attendance (attendance_id, employee_id, date, check_in, status, updated_at, data_source)
                        VALUES (?, ?, ?, ?, 'Present', ?, 'simulated')
                        """,
                        (new_id("ATT"), missing_emp["employee_id"], today_iso(), hm, now),
                    )
                    msg = f"[SIMULATED] Staff badge check-in for {missing_emp['emp_code']} ({missing_emp['name']}) at {hm}"
                    _log_activity(conn, active_user, action="SIMULATED_CHECKIN", record_type="employee", record_id=missing_emp["employee_id"], summary=msg, data_source="simulated")
                elif scenario == "advance_order":
                    ord_row = conn.execute("SELECT * FROM orders WHERE status != 'Delivered' ORDER BY is_delayed DESC, expected_delivery ASC LIMIT 1").fetchone()
                    if ord_row is None:
                        raise ApiError(400, "All medical transport dispatches are already delivered.")
                    stages = ["Placed", "Processing", "Dispatched", "In Transit", "Delivered"]
                    idx = stages.index(ord_row["status"])
                    next_stage = stages[min(idx + 1, len(stages) - 1)]
                    conn.execute(
                        "UPDATE orders SET status = ?, updated_at = ?, data_source = 'simulated' WHERE order_id = ?",
                        (next_stage, now, ord_row["order_id"]),
                    )
                    msg = f"[SIMULATED] Cold-chain GPS webhook updated {ord_row['order_id']} -> {next_stage}"
                    _log_activity(conn, active_user, action="SIMULATED_CARRIER_WEBHOOK", record_type="order", record_id=ord_row["order_id"], summary=msg, data_source="simulated")
                else:
                    raise ApiError(400, f"Unknown simulation scenario '{scenario}'.")

                alerts = _scoped_alerts(conn, role)
                _broadcast_change("ops_update", msg, {"simulated": True})
                return _json_response(200, {"message": msg, "alerts": alerts})

            if method == "POST" and path == "/api/reset-demo":
                require_permission(active_user, "data:reset")
                conn.executescript(
                    """
                    DELETE FROM attendance_audits;
                    DELETE FROM attendance;
                    DELETE FROM employees;
                    DELETE FROM interactions;
                    DELETE FROM customers;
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
                from .db import seed_sample_data

                seed_sample_data(conn)
                # Keep current admin logged in after demo reset by re-issuing or preserving token
                if token:
                    now_dt = datetime.now().astimezone()
                    conn.execute(
                        "INSERT INTO plas_sessions (token, user_id, desk_role, created_at, expires_at, revoked) VALUES (?, 'USR-ADMIN', 'admin', ?, ?, 0)",
                        (token, now_dt.isoformat(timespec="seconds"), (now_dt + timedelta(hours=12)).isoformat(timespec="seconds")),
                    )
                alerts = _scoped_alerts(conn, role)
                _broadcast_change("ops_update", "Healthcare sample dataset restored")
                return _json_response(200, {"message": "Healthcare sample dataset restored.", "alerts": alerts})

        raise ApiError(404, f"Endpoint '{method} {path}' not found.", "not_found")

    except AuthError as exc:
        return _json_response(exc.status, {"error": exc.message, "code": exc.code})
    except PermissionDeniedError as exc:
        return _json_response(403, {"error": str(exc), "code": "forbidden"})
    except ApiError as exc:
        return _json_response(exc.status, {"error": exc.message, "code": exc.code})
    except sqlite3.IntegrityError as exc:
        return _json_response(409, {"error": f"Database constraint error: {exc}", "code": "conflict"})
    except Exception as exc:
        return _json_response(500, {"error": f"Unexpected server error: {exc}", "code": "internal_error"})


def _json_response(status: int, payload: dict[str, Any]) -> tuple[int, dict[str, str], bytes]:
    return (
        status,
        {
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "no-store",
        },
        json.dumps(payload).encode("utf-8"),
    )
