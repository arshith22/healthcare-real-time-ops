"""Adaptive Operational Insights, Deduplicated Alert Engine, and BI Analytics."""

from __future__ import annotations

import statistics
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any

from .db import new_id, today_iso, utc_now_iso


def _upsert_alert(
    conn: sqlite3.Connection,
    *,
    event_key: str,
    alert_type: str,
    priority: str,
    title: str,
    message: str,
    suggestion: str,
    record_type: str,
    record_id: str,
    now: str,
) -> dict[str, Any]:
    """Create an alert if no unresolved alert exists for event_key, else update in place."""
    existing = conn.execute(
        "SELECT * FROM alerts WHERE event_key = ? AND status IN ('active', 'acknowledged') LIMIT 1",
        (event_key,),
    ).fetchone()
    if existing is not None:
        conn.execute(
            """
            UPDATE alerts
            SET priority = ?, title = ?, message = ?, suggestion = ?, updated_at = ?
            WHERE alert_id = ?
            """,
            (priority, title, message, suggestion, now, existing["alert_id"]),
        )
        updated = conn.execute(
            "SELECT * FROM alerts WHERE alert_id = ?", (existing["alert_id"],)
        ).fetchone()
        return dict(updated)

    alert_id = new_id("ALT")
    conn.execute(
        """
        INSERT INTO alerts (
            alert_id, event_key, type, priority, title, message, suggestion,
            record_type, record_id, status, created_at, updated_at, resolved_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, NULL)
        """,
        (
            alert_id,
            event_key,
            alert_type,
            priority,
            title,
            message,
            suggestion,
            record_type,
            record_id,
            now,
            now,
        ),
    )
    created = conn.execute(
        "SELECT * FROM alerts WHERE alert_id = ?", (alert_id,)
    ).fetchone()
    return dict(created)


def compute_product_predictions(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """Compute historical burn rate & projected days until stockout per product."""
    products = conn.execute("SELECT * FROM products").fetchall()
    cutoff = (date.today() - timedelta(days=7)).isoformat()
    tx_rows = conn.execute(
        """
        SELECT product_id, quantity, timestamp
        FROM inventory_transactions
        WHERE type = 'stock_out' AND substr(timestamp, 1, 10) >= ?
        """,
        (cutoff,),
    ).fetchall()

    burn_by_prod: dict[str, list[tuple[int, str]]] = {}
    for row in tx_rows:
        burn_by_prod.setdefault(row["product_id"], []).append(
            (int(row["quantity"]), str(row["timestamp"])[:10])
        )

    predictions: dict[str, dict[str, Any]] = {}
    for p in products:
        pid = p["product_id"]
        qty = int(p["quantity"])
        reorder = int(p["reorder_level"])
        entries = burn_by_prod.get(pid, [])
        total_out = sum(q for q, _ in entries)
        distinct_days = max(len({d for _, d in entries}), 1)
        # Smooth across at least a 5-day operational window for realistic daily rate
        window_days = max(distinct_days, 5)
        avg_daily_burn = round(total_out / window_days, 2) if total_out > 0 else 0.0
        days_left: float | None = (
            round(qty / avg_daily_burn, 1) if avg_daily_burn > 0 else None
        )
        recommended_order = max((reorder * 2) - qty, reorder) if qty < reorder else 0
        if recommended_order == 0 and days_left is not None and days_left <= 4.0:
            recommended_order = max(int(round(avg_daily_burn * 7)), reorder)

        predictions[pid] = {
            "avg_daily_burn": avg_daily_burn,
            "recent_7d_out": total_out,
            "days_to_stockout": days_left,
            "recommended_reorder_qty": recommended_order,
            "predictive_risk": bool(days_left is not None and days_left <= 4.0),
        }
    return predictions


def sync_operational_alerts(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """
    Evaluate all 5 Adaptive Operational Signals + Predictive Stockouts.
    Guarantees zero duplicate unresolved alerts via event_key deduplication,
    and auto-resolves alerts whose underlying operational condition cleared.
    """
    now = utc_now_iso()
    today = today_iso()
    active_keys: set[str] = set()

    # 1. Inventory: low stock below threshold & predictive stockout
    predictions = compute_product_predictions(conn)
    products = conn.execute("SELECT * FROM products").fetchall()
    for p in products:
        pid = p["product_id"]
        qty = int(p["quantity"])
        reorder = int(p["reorder_level"])
        pred = predictions.get(pid, {})
        if qty < reorder:
            key = f"low_stock:{pid}"
            active_keys.add(key)
            prio = "Critical" if qty == 0 else "High"
            rec_qty = max((reorder * 2) - qty, reorder)
            _upsert_alert(
                conn,
                event_key=key,
                alert_type="low_stock",
                priority=prio,
                title=f"Low Stock: {p['sku']} ({p['name']})",
                message=f"Available quantity ({qty}) is below reorder threshold ({reorder}) at {p['branch']}.",
                suggestion=f"Suggest replenishment review: raise PO for ~{rec_qty} units to restore safety stock.",
                record_type="product",
                record_id=pid,
                now=now,
            )
        elif pred.get("predictive_risk"):
            key = f"predictive_stockout:{pid}"
            active_keys.add(key)
            days_left = pred.get("days_to_stockout")
            burn = pred.get("avg_daily_burn")
            _upsert_alert(
                conn,
                event_key=key,
                alert_type="predictive_stockout",
                priority="Low",
                title=f"Predictive Burn Watch: {p['sku']}",
                message=f"Qty {qty} is above threshold ({reorder}), but recent burn ({burn}/day) projects stockout in ~{days_left} days.",
                suggestion=f"Review upcoming demand and schedule early replenishment ({pred.get('recommended_reorder_qty')} units).",
                record_type="product",
                record_id=pid,
                now=now,
            )

    # 2. Supply chain: shipment passes expected delivery date
    orders = conn.execute(
        """
        SELECT o.*, u.display_name AS responsible_name
        FROM orders o
        LEFT JOIN users u ON o.responsible_user_id = u.user_id
        """
    ).fetchall()
    for o in orders:
        oid = o["order_id"]
        is_delayed = 1 if (o["status"] != "Delivered" and str(o["expected_delivery"]) < today) else 0
        if int(o["is_delayed"]) != is_delayed:
            conn.execute(
                "UPDATE orders SET is_delayed = ? WHERE order_id = ?", (is_delayed, oid)
            )
        if is_delayed:
            key = f"delayed_order:{oid}"
            active_keys.add(key)
            resp_name = o["responsible_name"] or o["responsible_user_id"]
            _upsert_alert(
                conn,
                event_key=key,
                alert_type="delayed_shipment",
                priority="High",
                title=f"Delayed Order: {oid} ({o['supplier_name']})",
                message=f"Stage '{o['status']}' passed expected delivery {o['expected_delivery']} for {o['item_summary']}.",
                suggestion=f"Flagged delayed; notify responsible owner ({resp_name}) to expedite carrier.",
                record_type="order",
                record_id=oid,
                now=now,
            )

    # 3. CRM: customer follow-up becomes overdue
    interactions = conn.execute(
        """
        SELECT i.*, c.name AS customer_name, c.company AS company
        FROM interactions i
        JOIN customers c ON i.customer_id = c.customer_id
        WHERE i.follow_up_date IS NOT NULL AND i.follow_up_date != ''
        """
    ).fetchall()
    for inter in interactions:
        iid = inter["interaction_id"]
        st = inter["status"]
        fdate = str(inter["follow_up_date"])
        if st in ("Pending", "Overdue") and fdate < today:
            if st != "Overdue":
                conn.execute(
                    "UPDATE interactions SET status = 'Overdue' WHERE interaction_id = ?",
                    (iid,),
                )
            key = f"overdue_followup:{iid}"
            active_keys.add(key)
            _upsert_alert(
                conn,
                event_key=key,
                alert_type="overdue_followup",
                priority="Medium",
                title=f"Overdue Follow-Up: {inter['company']}",
                message=f"Follow-up with {inter['customer_name']} was due {fdate} ({inter['interaction_type']}).",
                suggestion="Show pending follow-up reminder and record latest customer outcome.",
                record_type="customer",
                record_id=inter["customer_id"],
                now=now,
            )
        elif st == "Overdue" and fdate >= today:
            conn.execute(
                "UPDATE interactions SET status = 'Pending' WHERE interaction_id = ?",
                (iid,),
            )

    # 4. Employees: attendance record missing for today
    employees = conn.execute("SELECT * FROM employees WHERE active = 1").fetchall()
    today_att = {
        row["employee_id"]
        for row in conn.execute(
            "SELECT employee_id FROM attendance WHERE date = ?", (today,)
        ).fetchall()
    }
    for emp in employees:
        eid = emp["employee_id"]
        if eid not in today_att:
            key = f"missing_attendance:{eid}:{today}"
            active_keys.add(key)
            _upsert_alert(
                conn,
                event_key=key,
                alert_type="missing_attendance",
                priority="Medium",
                title=f"Missing Attendance: {emp['emp_code']} · {emp['name']}",
                message=f"No check-in or absence status logged today ({today}) for {emp['department']} ({emp['branch']}).",
                suggestion="Flagged for manager verification — confirm shift presence or record approved leave/absence.",
                record_type="employee",
                record_id=eid,
                now=now,
            )

    # 5. Sudden change in stock/sales movement (statistical review signal without claiming cause!)
    for p in products:
        pid = p["product_id"]
        txs = conn.execute(
            """
            SELECT transaction_id, type, quantity, previous_qty, timestamp
            FROM inventory_transactions
            WHERE product_id = ? AND type IN ('stock_in', 'stock_out')
            ORDER BY timestamp DESC
            LIMIT 12
            """,
            (pid,),
        ).fetchall()
        if len(txs) >= 2:
            latest = txs[0]
            latest_date = str(latest["timestamp"])[:10]
            # Only flag recent anomalies (today or yesterday)
            if latest_date >= (date.today() - timedelta(days=1)).isoformat():
                baseline_vals = [abs(int(t["quantity"])) for t in txs[1:]]
                median_qty = max(statistics.median(baseline_vals), 1.0)
                latest_qty = abs(int(latest["quantity"]))
                prev_qty = max(int(latest["previous_qty"]), 1)
                ratio = round(latest_qty / median_qty, 1)
                pct_swing = round((latest_qty / prev_qty) * 100, 1)
                if (latest_qty >= median_qty * 2.5 and latest_qty >= 10) or (
                    latest["type"] == "stock_out" and latest_qty >= prev_qty * 0.6 and latest_qty >= 10
                ):
                    key = f"movement_spike:{pid}:{latest_date}"
                    active_keys.add(key)
                    _upsert_alert(
                        conn,
                        event_key=key,
                        alert_type="movement_spike",
                        priority="Medium",
                        title=f"Sudden Stock Movement: {p['sku']}",
                        message=(
                            f"Observed {latest['type']} of {latest_qty} units ({ratio}x baseline median, "
                            f"{pct_swing}% of prior stock) on {latest_date}."
                        ),
                        suggestion=(
                            "Highlighted for review; verify against source dispatch/receipt logs "
                            "(no cause inferred without supporting evidence)."
                        ),
                        record_type="product",
                        record_id=pid,
                        now=now,
                    )

    # Auto-resolve any previously active/acknowledged alerts whose condition cleared
    unresolved = conn.execute(
        "SELECT alert_id, event_key FROM alerts WHERE status IN ('active', 'acknowledged')"
    ).fetchall()
    for row in unresolved:
        if row["event_key"] not in active_keys:
            conn.execute(
                "UPDATE alerts SET status = 'resolved', resolved_at = ?, updated_at = ? WHERE alert_id = ?",
                (now, now, row["alert_id"]),
            )

    all_alerts = conn.execute(
        """
        SELECT * FROM alerts
        ORDER BY
            CASE status WHEN 'active' THEN 1 WHEN 'acknowledged' THEN 2 ELSE 3 END,
            CASE priority WHEN 'Critical' THEN 1 WHEN 'High' THEN 2 WHEN 'Medium' THEN 3 ELSE 4 END,
            updated_at DESC
        """
    ).fetchall()
    return [dict(a) for a in all_alerts]


def build_analytics_payload(
    conn: sqlite3.Connection,
    *,
    branch: str | None = None,
    category: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    """Aggregate KPI metrics, BI charts, supplier delivery scorecards, and data-source provenance."""
    today = today_iso()
    date_from_val = date_from or (date.today() - timedelta(days=6)).isoformat()
    date_to_val = date_to or today

    prod_where = ["1=1"]
    prod_params: list[Any] = []
    if branch and branch != "ALL":
        prod_where.append("branch = ?")
        prod_params.append(branch)
    if category and category != "ALL":
        prod_where.append("category = ?")
        prod_params.append(category)

    products = conn.execute(
        f"SELECT * FROM products WHERE {' AND '.join(prod_where)} ORDER BY name",
        prod_params,
    ).fetchall()
    predictions = compute_product_predictions(conn)

    total_units = sum(int(p["quantity"]) for p in products)
    total_stock_value = round(
        sum(int(p["quantity"]) * float(p["unit_price"]) for p in products), 2
    )
    low_stock_count = sum(
        1 for p in products if int(p["quantity"]) < int(p["reorder_level"])
    )
    predictive_risk_count = sum(
        1
        for p in products
        if int(p["quantity"]) >= int(p["reorder_level"])
        and predictions.get(p["product_id"], {}).get("predictive_risk")
    )

    # Stock movement by date
    tx_rows = conn.execute(
        """
        SELECT substr(t.timestamp, 1, 10) AS tx_date, t.type, SUM(ABS(t.quantity)) AS qty
        FROM inventory_transactions t
        JOIN products p ON t.product_id = p.product_id
        WHERE substr(t.timestamp, 1, 10) BETWEEN ? AND ?
          AND (? = 'ALL' OR p.branch = ?)
          AND (? = 'ALL' OR p.category = ?)
        GROUP BY tx_date, t.type
        ORDER BY tx_date ASC
        """,
        (
            date_from_val,
            date_to_val,
            branch or "ALL",
            branch or "ALL",
            category or "ALL",
            category or "ALL",
        ),
    ).fetchall()
    movement_map: dict[str, dict[str, int]] = {}
    for r in tx_rows:
        d = r["tx_date"]
        movement_map.setdefault(d, {"date": d, "stock_in": 0, "stock_out": 0, "adjustment": 0})
        movement_map[d][r["type"]] = int(r["qty"])
    inventory_movement_series = list(movement_map.values())

    # Stock levels comparison for bar chart
    stock_bars = [
        {
            "sku": p["sku"],
            "name": p["name"],
            "quantity": int(p["quantity"]),
            "reorder_level": int(p["reorder_level"]),
            "low": int(p["quantity"]) < int(p["reorder_level"]),
        }
        for p in products
    ]

    # Customers pipeline
    cust_where = "1=1" if not branch or branch == "ALL" else "branch = ?"
    cust_params = [] if not branch or branch == "ALL" else [branch]
    cust_rows = conn.execute(
        f"SELECT status, COUNT(*) AS cnt, COALESCE(SUM(estimated_value), 0) AS val FROM customers WHERE {cust_where} GROUP BY status",
        cust_params,
    ).fetchall()
    stages_order = ["Lead", "Enquiry", "Active", "Follow-up Needed", "Closed"]
    cust_stage_map = {r["status"]: {"count": int(r["cnt"]), "value": float(r["val"])} for r in cust_rows}
    customer_pipeline = [
        {
            "status": st,
            "count": cust_stage_map.get(st, {}).get("count", 0),
            "value": round(cust_stage_map.get(st, {}).get("value", 0.0), 2),
        }
        for st in stages_order
    ]

    pending_followups = conn.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM interactions i
        JOIN customers c ON i.customer_id = c.customer_id
        WHERE i.status IN ('Pending', 'Overdue')
          AND (? = 'ALL' OR c.branch = ?)
        """,
        (branch or "ALL", branch or "ALL"),
    ).fetchone()["cnt"]
    overdue_followups = conn.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM interactions i
        JOIN customers c ON i.customer_id = c.customer_id
        WHERE (i.status = 'Overdue' OR (i.status = 'Pending' AND i.follow_up_date < ?))
          AND (? = 'ALL' OR c.branch = ?)
        """,
        (today, branch or "ALL", branch or "ALL"),
    ).fetchone()["cnt"]

    # Attendance trends & today's summary
    emp_rows = conn.execute(
        "SELECT * FROM employees WHERE active = 1 AND (? = 'ALL' OR branch = ?)",
        (branch or "ALL", branch or "ALL"),
    ).fetchall()
    total_employees = len(emp_rows)
    today_att_rows = conn.execute(
        """
        SELECT a.status
        FROM attendance a
        JOIN employees e ON a.employee_id = e.employee_id
        WHERE a.date = ? AND e.active = 1 AND (? = 'ALL' OR e.branch = ?)
        """,
        (today, branch or "ALL", branch or "ALL"),
    ).fetchall()
    present_today = sum(1 for r in today_att_rows if r["status"] in ("Present", "Late", "Checked Out"))
    late_today = sum(1 for r in today_att_rows if r["status"] == "Late")
    absent_today = sum(1 for r in today_att_rows if r["status"] in ("Absent", "On Leave"))
    missing_today = max(total_employees - len(today_att_rows), 0)

    att_trend_rows = conn.execute(
        """
        SELECT a.date, a.status, COUNT(*) AS cnt
        FROM attendance a
        JOIN employees e ON a.employee_id = e.employee_id
        WHERE a.date BETWEEN ? AND ? AND (? = 'ALL' OR e.branch = ?)
        GROUP BY a.date, a.status
        ORDER BY a.date ASC
        """,
        (date_from_val, date_to_val, branch or "ALL", branch or "ALL"),
    ).fetchall()
    att_map: dict[str, dict[str, Any]] = {}
    for r in att_trend_rows:
        d = r["date"]
        att_map.setdefault(d, {"date": d, "present": 0, "late": 0, "absent": 0})
        if r["status"] in ("Present", "Checked Out"):
            att_map[d]["present"] += int(r["cnt"])
        elif r["status"] == "Late":
            att_map[d]["late"] += int(r["cnt"])
        else:
            att_map[d]["absent"] += int(r["cnt"])
    attendance_trend = list(att_map.values())

    # Orders & supplier performance
    order_rows = conn.execute(
        "SELECT * FROM orders WHERE (? = 'ALL' OR branch = ?)",
        (branch or "ALL", branch or "ALL"),
    ).fetchall()
    order_stages = ["Placed", "Processing", "Dispatched", "In Transit", "Delivered"]
    stage_counts = {st: 0 for st in order_stages}
    delayed_orders = 0
    supplier_stats: dict[str, dict[str, Any]] = {}
    for o in order_rows:
        st = o["status"]
        stage_counts[st] = stage_counts.get(st, 0) + 1
        is_del = int(o["is_delayed"]) == 1 or (
            st != "Delivered" and str(o["expected_delivery"]) < today
        )
        if is_del:
            delayed_orders += 1
        sname = o["supplier_name"]
        srec = supplier_stats.setdefault(
            sname,
            {"supplier_name": sname, "total": 0, "delivered": 0, "delayed": 0, "on_time_rate": 100.0},
        )
        srec["total"] += 1
        if st == "Delivered":
            srec["delivered"] += 1
        if is_del:
            srec["delayed"] += 1

    for srec in supplier_stats.values():
        non_delayed = max(srec["total"] - srec["delayed"], 0)
        srec["on_time_rate"] = round((non_delayed / srec["total"]) * 100, 1) if srec["total"] else 100.0

    # Data-source breakdown (sample vs live vs simulated)
    provenance_counts = {"sample": 0, "live": 0, "simulated": 0}
    for tbl in ("products", "inventory_transactions", "customers", "interactions", "employees", "attendance", "orders"):
        rows = conn.execute(f"SELECT data_source, COUNT(*) AS cnt FROM {tbl} GROUP BY data_source").fetchall()
        for r in rows:
            src = r["data_source"] if r["data_source"] in provenance_counts else "live"
            provenance_counts[src] += int(r["cnt"])

    active_alerts_cnt = conn.execute(
        "SELECT COUNT(*) AS cnt FROM alerts WHERE status = 'active'"
    ).fetchone()["cnt"]

    return {
        "generated_at": utc_now_iso(),
        "filters": {
            "branch": branch or "ALL",
            "category": category or "ALL",
            "date_from": date_from_val,
            "date_to": date_to_val,
        },
        "kpis": {
            "total_skus": len(products),
            "total_units": total_units,
            "total_stock_value": total_stock_value,
            "low_stock_count": low_stock_count,
            "predictive_risk_count": predictive_risk_count,
            "total_customers": sum(s["count"] for s in customer_pipeline),
            "pending_followups": pending_followups,
            "overdue_followups": overdue_followups,
            "total_employees": total_employees,
            "present_today": present_today,
            "late_today": late_today,
            "absent_today": absent_today,
            "missing_today": missing_today,
            "total_orders": len(order_rows),
            "delayed_orders": delayed_orders,
            "active_alerts": active_alerts_cnt,
        },
        "charts": {
            "stock_bars": stock_bars,
            "inventory_movement": inventory_movement_series,
            "customer_pipeline": customer_pipeline,
            "attendance_trend": attendance_trend,
            "order_stages": [{"stage": st, "count": stage_counts[st]} for st in order_stages],
            "supplier_performance": sorted(
                supplier_stats.values(), key=lambda s: (-s["total"], s["supplier_name"])
            ),
        },
        "data_provenance": provenance_counts,
    }
