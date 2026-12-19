"""Comprehensive tests for strict 4-desk isolation, Ambulance + Medicine Transport, PLAS & SSE."""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
import urllib.request
from datetime import date, timedelta
from pathlib import Path

from api.index import create_vercel_app
from backend.db import get_db_path, init_db
from backend.handlers import handle_api_request
from backend.plas import DEMO_DESK_CREDENTIALS
from backend.server import create_server
from backend.wsgi_app import create_wsgi_app


class TestHealthcareStrictDesks(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_healthcare.db"
        init_db(self.db_path, seed_if_empty=True)
        self.tokens = {
            "admin": self._login("admin", "admin.ops", DEMO_DESK_CREDENTIALS["admin.ops"]),
            "nurse": self._login("nurse", "nurse.ward", DEMO_DESK_CREDENTIALS["nurse.ward"]),
            "pharmacy": self._login("pharmacy", "pharmacy.disp", DEMO_DESK_CREDENTIALS["pharmacy.disp"]),
            "transport": self._login("transport", "transport.fleet", DEMO_DESK_CREDENTIALS["transport.fleet"]),
        }

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _raw_api(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        token: str | None = None,
    ) -> tuple[int, dict]:
        raw = json.dumps(body).encode("utf-8") if body is not None else b""
        headers = {"authorization": f"Bearer {token}"} if token else {}
        status, resp_hdrs, resp_bytes = handle_api_request(
            method, path, raw, headers, db_path=self.db_path
        )
        ct = resp_hdrs.get("Content-Type", "")
        if "application/json" in ct:
            return status, json.loads(resp_bytes.decode("utf-8"))
        return status, {"raw": resp_bytes.decode("utf-8")}

    def _login(self, desk: str, username: str, password: str) -> str:
        st, data = self._raw_api(
            "POST",
            "/api/auth/login",
            {"desk": desk, "username": username, "password": password},
        )
        self.assertEqual(st, 200, f"Login failed for {desk}: {data}")
        return data["token"]

    def api(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        desk: str = "admin",
    ) -> tuple[int, dict]:
        return self._raw_api(method, path, body, token=self.tokens[desk])

    def test_01_plas_4_desk_auth_lockout_and_rotation(self) -> None:
        st_unauth, _ = self._raw_api("GET", "/api/bootstrap")
        self.assertEqual(st_unauth, 401)

        st_desks, desks_data = self._raw_api("GET", "/api/auth/desks")
        self.assertEqual(st_desks, 200)
        self.assertEqual([d["role"] for d in desks_data["desks"]], ["admin", "nurse", "pharmacy", "transport"])

        # Desk mismatch blocked
        st_mis, _ = self._raw_api(
            "POST",
            "/api/auth/login",
            {"desk": "admin", "username": "nurse.ward", "password": DEMO_DESK_CREDENTIALS["nurse.ward"]},
        )
        self.assertEqual(st_mis, 403)

        # 5 failed attempts trigger PLAS lockout (423), then Admin unlocks
        for _ in range(4):
            st_f, _ = self._raw_api(
                "POST",
                "/api/auth/login",
                {"desk": "transport", "username": "transport.fleet", "password": "WrongPassword1!"},
            )
            self.assertEqual(st_f, 401)
        st_lock, _ = self._raw_api(
            "POST",
            "/api/auth/login",
            {"desk": "transport", "username": "transport.fleet", "password": "WrongPassword1!"},
        )
        self.assertEqual(st_lock, 423)

        st_unl, unl_data = self.api(
            "POST",
            "/api/plas/admin-rotate",
            {"target_user_id": "USR-TRANS", "unlock_only": True},
            desk="admin",
        )
        self.assertEqual(st_unl, 200)
        self.assertFalse(unl_data["user"]["is_locked"])

        # Nurse password change + Admin rotation on Pharmacy
        st_chg, _ = self.api(
            "POST",
            "/api/plas/change-password",
            {"current_password": DEMO_DESK_CREDENTIALS["nurse.ward"], "new_password": "NurseStrong@2026"},
            desk="nurse",
        )
        self.assertEqual(st_chg, 200)
        self.tokens["nurse"] = self._login("nurse", "nurse.ward", "NurseStrong@2026")

        st_rot, rot_data = self.api(
            "POST",
            "/api/plas/admin-rotate",
            {"target_user_id": "USR-PHARM", "force_rotate": True},
            desk="admin",
        )
        self.assertEqual(st_rot, 200)
        gen_pw = rot_data["generated_password"]
        self.assertEqual(self.api("GET", "/api/products", desk="pharmacy")[0], 401)
        self.tokens["pharmacy"] = self._login("pharmacy", "pharmacy.disp", gen_pw)

    def test_02_strict_isolation_nurse_only_patients(self) -> None:
        # Nurse CAN view/create patients and log follow-up notes
        st_c, c_data = self.api("GET", "/api/customers", desk="nurse")
        self.assertEqual(st_c, 200)
        self.assertTrue(len(c_data["customers"]) >= 1)

        yesterday = (date.today() - timedelta(days=1)).isoformat()
        st_new, created = self.api(
            "POST",
            "/api/customers",
            {"name": "Lakshmi R", "company": "Cardiology Ward", "contact": "Inpatient", "status": "Active"},
            desk="nurse",
        )
        self.assertEqual(st_new, 201)
        st_int, int_res = self.api(
            "POST",
            "/api/interactions",
            {"customer_id": created["customer"]["customer_id"], "note": "Vitals check", "follow_up_date": yesterday},
            desk="nurse",
        )
        self.assertEqual(st_int, 201)
        self.assertTrue(all(a["record_type"] == "customer" for a in int_res["alerts"]))

        # Nurse DENIED all non-patient modules (403)
        for method, ep in [
            ("GET", "/api/products"),
            ("GET", "/api/inventory/transactions"),
            ("GET", "/api/ambulances"),
            ("GET", "/api/orders"),
            ("GET", "/api/employees"),
            ("GET", "/api/attendance"),
            ("GET", "/api/analytics"),
            ("GET", "/api/users"),
            ("GET", "/api/plas/logs"),
            ("GET", "/api/export/customers"),
        ]:
            st, _ = self.api(method, ep, desk="nurse")
            self.assertEqual(st, 403, f"Expected 403 for nurse on {ep}, got {st}")

        # Nurse bootstrap returns ONLY customer alerts & no other desk data
        _, boot = self.api("GET", "/api/bootstrap", desk="nurse")
        self.assertTrue(all(a["record_type"] == "customer" for a in boot["alerts"]))
        self.assertEqual(boot["users"], [])
        self.assertEqual(boot["activity"], [])

    def test_03_strict_isolation_pharmacy_only_medicines(self) -> None:
        # Pharmacy CAN view/add medicines, adjust stock, scan barcode
        st_p, p_data = self.api("GET", "/api/products", desk="pharmacy")
        self.assertEqual(st_p, 200)
        self.assertTrue(len(p_data["products"]) >= 1)

        st_tx, tx_data = self.api(
            "POST",
            "/api/inventory/transactions",
            {"code": "8904010050011", "type": "stock_out", "quantity": 25, "note": "Pharmacy dispense"},
            desk="pharmacy",
        )
        self.assertEqual(st_tx, 201)
        self.assertTrue(all(a["record_type"] == "product" for a in tx_data["alerts"]))
        low = [a for a in tx_data["alerts"] if a["event_key"] == "low_stock:PRD-101"]
        self.assertEqual(len(low), 1)

        # Pharmacy DENIED patients, ambulances, orders, attendance, analytics, admin (403)
        for method, ep in [
            ("GET", "/api/customers"),
            ("GET", "/api/ambulances"),
            ("GET", "/api/orders"),
            ("GET", "/api/employees"),
            ("GET", "/api/attendance"),
            ("GET", "/api/analytics"),
            ("GET", "/api/users"),
            ("GET", "/api/export/inventory"),
        ]:
            st, _ = self.api(method, ep, desk="pharmacy")
            self.assertEqual(st, 403, f"Expected 403 for pharmacy on {ep}, got {st}")

        _, boot = self.api("GET", "/api/bootstrap", desk="pharmacy")
        self.assertTrue(all(a["record_type"] == "product" for a in boot["alerts"]))

    def test_04_strict_isolation_transport_only_ambulances_and_med_transport(self) -> None:
        # Transport CAN view/add/update ambulances
        st_a, a_data = self.api("GET", "/api/ambulances", desk="transport")
        self.assertEqual(st_a, 200)
        self.assertEqual(len(a_data["ambulances"]), 4)

        st_add, add_amb = self.api(
            "POST",
            "/api/ambulances",
            {
                "unit_code": "AMB-105",
                "vehicle_number": "TN-38-HC-1085",
                "ambulance_type": "Cold-Chain Med Van",
                "driver_name": "Arvind S",
                "status": "Dispatched",
                "current_location": "Central Pharmacy Hub",
                "destination": "Main Hospital Campus",
            },
            desk="transport",
        )
        self.assertEqual(st_add, 201)
        aid = add_amb["ambulance"]["ambulance_id"]

        st_upd_a, upd_a = self.api(
            "PUT",
            f"/api/ambulances/{aid}",
            {"status": "Available", "current_location": "Main Hospital Campus Bay 1", "destination": "Standby"},
            desk="transport",
        )
        self.assertEqual(st_upd_a, 200)
        self.assertEqual(upd_a["ambulance"]["status"], "Available")

        # Transport CAN view/create/update medicine transport dispatches
        st_o, o_data = self.api("GET", "/api/orders", desk="transport")
        self.assertEqual(st_o, 200)
        self.assertTrue(len(o_data["orders"]) >= 1)

        st_ord_upd, upd_o = self.api(
            "PUT",
            "/api/orders/ORD-501",
            {"status": "Delivered", "auto_restock": True},
            desk="transport",
        )
        self.assertEqual(st_ord_upd, 200)
        self.assertEqual(upd_o["order"]["is_delayed"], 0)
        self.assertTrue(all(a["record_type"] in {"order", "ambulance"} for a in upd_o["alerts"]))

        # Transport DENIED patients, medicines, attendance, analytics, admin (403)
        for method, ep in [
            ("GET", "/api/customers"),
            ("GET", "/api/products"),
            ("GET", "/api/inventory/transactions"),
            ("GET", "/api/employees"),
            ("GET", "/api/attendance"),
            ("GET", "/api/analytics"),
            ("GET", "/api/users"),
            ("GET", "/api/export/orders"),
        ]:
            st, _ = self.api(method, ep, desk="transport")
            self.assertEqual(st, 403, f"Expected 403 for transport on {ep}, got {st}")

    def test_05_admin_full_access_across_all_modules(self) -> None:
        for ep in [
            "/api/bootstrap",
            "/api/products",
            "/api/inventory/transactions",
            "/api/customers",
            "/api/employees",
            "/api/attendance",
            "/api/ambulances",
            "/api/orders",
            "/api/analytics",
            "/api/activity",
            "/api/users",
            "/api/plas/logs",
            "/api/export/inventory",
            "/api/export/customers",
            "/api/export/orders",
        ]:
            st, _ = self.api("GET", ep, desk="admin")
            self.assertEqual(st, 200, f"Expected 200 for admin on {ep}, got {st}")

        # Admin attendance audit correction & validation
        today = date.today().isoformat()
        st_bad, _ = self.api(
            "POST",
            "/api/attendance/correct",
            {"employee_id": "EMP-003", "date": today, "status": "Present", "reason": ""},
            desk="admin",
        )
        self.assertEqual(st_bad, 400)
        st_ok, d_ok = self.api(
            "POST",
            "/api/attendance/correct",
            {"employee_id": "EMP-003", "date": today, "status": "Present", "check_in": "08:25", "reason": "Verified ER shift"},
            desk="admin",
        )
        self.assertEqual(st_ok, 200)
        self.assertEqual(d_ok["audit"]["reason"], "Verified ER shift")

    def test_06_live_http_server_sse_and_persistence(self) -> None:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        server = create_server(host="127.0.0.1", port=0, db_path=self.db_path)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            with opener.open(f"http://127.0.0.1:{port}/") as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("Healthcare", resp.read().decode("utf-8"))

            received: list[str] = []
            ready = threading.Event()

            def listen_sse() -> None:
                with opener.open(f"http://127.0.0.1:{port}/api/events", timeout=5) as sse_resp:
                    ready.set()
                    deadline = time.time() + 4.0
                    while time.time() < deadline:
                        line = sse_resp.readline().decode("utf-8", errors="ignore")
                        if not line:
                            break
                        received.append(line)
                        if "ops_update" in line:
                            received.append(sse_resp.readline().decode("utf-8", errors="ignore"))
                            break

            sse_thread = threading.Thread(target=listen_sse, daemon=True)
            sse_thread.start()
            self.assertTrue(ready.wait(timeout=3.0))
            time.sleep(0.15)

            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/ambulances",
                data=json.dumps({
                    "unit_code": "AMB-199",
                    "vehicle_number": "TN-38-HC-1999",
                    "driver_name": "Live Driver",
                    "current_location": "Main Hospital Campus",
                }).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.tokens['transport']}"},
                method="POST",
            )
            with opener.open(req) as amb_resp:
                self.assertEqual(amb_resp.status, 201)

            sse_thread.join(timeout=3.0)
            self.assertIn("event: ops_update", "".join(received))
        finally:
            server.shutdown()
            server.server_close()

        # Verify persistence across restart
        server2 = create_server(host="127.0.0.1", port=0, db_path=self.db_path)
        port2 = server2.server_address[1]
        t2 = threading.Thread(target=server2.serve_forever, daemon=True)
        t2.start()
        try:
            amb_req = urllib.request.Request(
                f"http://127.0.0.1:{port2}/api/ambulances",
                headers={"Authorization": f"Bearer {self.tokens['transport']}"},
            )
            with opener.open(amb_req) as resp2:
                data2 = json.loads(resp2.read().decode("utf-8"))
                self.assertTrue(any(a["unit_code"] == "AMB-199" for a in data2["ambulances"]))
        finally:
            server2.shutdown()
            server2.server_close()

    def test_07_wsgi_application_for_pythonanywhere(self) -> None:
        from wsgiref.simple_server import WSGIRequestHandler, make_server

        class QuietWSGIHandler(WSGIRequestHandler):
            def log_message(self, format: str, *args) -> None:
                pass

        wsgi_app = create_wsgi_app(db_path=self.db_path)
        httpd = make_server("127.0.0.1", 0, wsgi_app, handler_class=QuietWSGIHandler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(f"http://127.0.0.1:{port}/") as r:
                self.assertEqual(r.status, 200)
                self.assertIn("Healthcare", r.read().decode("utf-8"))

            with opener.open(f"http://127.0.0.1:{port}/styles.css") as r_css:
                self.assertEqual(r_css.status, 200)
                self.assertIn("text/css", r_css.headers.get("Content-Type", ""))

            with opener.open(f"http://127.0.0.1:{port}/js/app.js") as r_js:
                self.assertEqual(r_js.status, 200)
                self.assertIn("javascript", r_js.headers.get("Content-Type", ""))

            with opener.open(f"http://127.0.0.1:{port}/api/events") as r_sse:
                self.assertEqual(r_sse.status, 200)
                self.assertIn("event: connected", r_sse.read().decode("utf-8"))

            login_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/auth/login",
                data=json.dumps({"desk_role": "nurse", "username": "nurse.ward", "password": DEMO_DESK_CREDENTIALS["nurse.ward"]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with opener.open(login_req) as r_login:
                self.assertEqual(r_login.status, 200)
                tok = json.loads(r_login.read().decode("utf-8"))["token"]

            cust_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/customers",
                headers={"Authorization": f"Bearer {tok}"},
            )
            with opener.open(cust_req) as r_cust:
                self.assertEqual(r_cust.status, 200)
                self.assertTrue(len(json.loads(r_cust.read().decode("utf-8"))["customers"]) >= 1)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_08_vercel_api_index_wrapper_and_tmp_db_fallback(self) -> None:
        import os
        from wsgiref.simple_server import WSGIRequestHandler, make_server

        class QuietWSGIHandler(WSGIRequestHandler):
            def log_message(self, format: str, *args) -> None:
                pass

        old_vercel = os.environ.get("VERCEL")
        old_ops = os.environ.get("OPS_DB_PATH")
        try:
            os.environ.pop("OPS_DB_PATH", None)
            os.environ["VERCEL"] = "1"
            self.assertEqual(get_db_path(), Path("/tmp/healthcare_ops.db"))
        finally:
            if old_vercel is None:
                os.environ.pop("VERCEL", None)
            else:
                os.environ["VERCEL"] = old_vercel
            if old_ops is not None:
                os.environ["OPS_DB_PATH"] = old_ops

        vercel_app = create_vercel_app(create_wsgi_app(db_path=self.db_path))
        httpd = make_server("127.0.0.1", 0, vercel_app, handler_class=QuietWSGIHandler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            # Simulate Vercel rewrite destination `/api/index?__path=/` and `/api/index?__path=/styles.css`
            with opener.open(f"http://127.0.0.1:{port}/api/index?__path=/") as r_html:
                self.assertEqual(r_html.status, 200)
                self.assertIn("Healthcare", r_html.read().decode("utf-8"))

            with opener.open(f"http://127.0.0.1:{port}/api/index?__path=/styles.css") as r_css:
                self.assertEqual(r_css.status, 200)
                self.assertIn("text/css", r_css.headers.get("Content-Type", ""))

            # Simulate Vercel rewrite with forwarded query params
            api_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/index?__path=/api/products&branch=ALL",
                headers={"Authorization": f"Bearer {self.tokens['pharmacy']}"},
            )
            with opener.open(api_req) as r_prod:
                self.assertEqual(r_prod.status, 200)
                self.assertTrue(len(json.loads(r_prod.read().decode("utf-8"))["products"]) >= 1)
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
