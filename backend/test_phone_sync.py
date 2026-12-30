"""End-to-end tests for phone pairing and sync over a real TLS connection."""

from datetime import datetime, timedelta
import hashlib
import http.client
import json
import os
from pathlib import Path
import ssl
import tempfile
import time
import unittest
from unittest.mock import patch

import database
import database_path
import device_routes
import devices
import focus_engine
import main
from sync_server import SyncServer


class PhoneSyncTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        environment = patch.dict(os.environ, {
            database_path.DATABASE_PATH_ENV: str(Path(folder.name) / "test.db")
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.addCleanup(focus_engine.set_custom_rules, [])
        database.init_database()
        self.server = SyncServer(port=0, host="127.0.0.1")
        self.server.start(device_routes._sync_app, Path(folder.name) / "sync")
        self.addCleanup(self.server.stop)

    def call(self, method, path, body=None, token=None):
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        connection = http.client.HTTPSConnection(
            "127.0.0.1", self.server.port, context=context, timeout=10
        )
        try:
            connection.connect()
            # The phone trusts exactly the certificate named in the QR code.
            seen = hashlib.sha256(connection.sock.getpeercert(True)).hexdigest()
            self.assertEqual(seen, self.server.fingerprint)
            headers = {"Content-Type": "application/json"}
            if token:
                headers["Authorization"] = f"Bearer {token}"
            connection.request(
                method, path, json.dumps(body) if body is not None else None, headers
            )
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def pair(self):
        status, result = self.call("POST", "/sync/pair", {
            "code": devices.pairing_codes.create(), "name": "Test phone",
        })
        self.assertEqual(status, 201)
        return result

    @staticmethod
    def record(record_id="1", package="com.instagram.android", label="Instagram",
               seconds=60, started=None):
        started = started or datetime.now() - timedelta(seconds=seconds)
        return {
            "id": record_id, "package": package, "label": label,
            "started_at_ms": int(started.timestamp() * 1000),
            "duration_seconds": seconds,
        }

    def test_unpaired_requests_are_rejected(self):
        for method, path in (
            ("GET", "/sync/state"), ("POST", "/sync/usage"),
            ("POST", "/sync/session/start"), ("POST", "/sync/unpair"),
            ("GET", "/api/history"),
        ):
            self.assertEqual(self.call(method, path, {}, "wrong")[0], 401, path)

    def test_pairing_code_is_single_use_limited_and_expires(self):
        code = devices.pairing_codes.create()
        body = {"code": code, "name": "Phone"}
        self.assertEqual(self.call("POST", "/sync/pair", body)[0], 201)
        self.assertEqual(self.call("POST", "/sync/pair", body)[0], 403)
        code = devices.pairing_codes.create()
        for _ in range(devices.MAX_PAIRING_ATTEMPTS):
            self.assertFalse(devices.pairing_codes.redeem("guess"))
        self.assertFalse(devices.pairing_codes.redeem(code))
        code = devices.pairing_codes.create()
        later = time.monotonic() + devices.PAIRING_CODE_TTL_SECONDS + 1
        with patch.object(devices.time, "monotonic", return_value=later):
            self.assertFalse(devices.pairing_codes.redeem(code))

    def test_token_is_not_stored_and_removal_revokes_access(self):
        paired = self.pair()
        conn = database.get_connection()
        stored = conn.execute("SELECT token_hash FROM devices").fetchone()[0]
        conn.close()
        self.assertNotIn(paired["token"], stored)
        token = paired["token"]
        self.call("POST", "/sync/usage", {"records": [self.record()]}, token)
        self.assertTrue(devices.remove_device(paired["device_id"]))
        self.assertEqual(self.call("GET", "/sync/state", token=token)[0], 401)
        self.assertFalse(devices.get_mobile_summary()["available"])

    def test_repeated_upload_does_not_double_count(self):
        token = self.pair()["token"]
        noon = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
        record = self.record(started=noon)
        payload = devices.save_usage
        device_id = devices.list_devices()[0]["id"]
        future = int((noon + timedelta(hours=1)).timestamp() * 1000)
        payload(device_id, [record], now_ms=future)
        payload(device_id, [record], now_ms=future)
        payload(device_id, [{**record, "duration_seconds": 90}], now_ms=future)
        summary = devices.get_mobile_summary(noon + timedelta(hours=1))
        self.assertEqual(summary["total_seconds"], 90)
        self.assertEqual(summary["distracted_seconds"], 90)
        self.assertEqual(self.call("GET", "/sync/state", token=token)[0], 200)

    def test_invalid_uploads_are_rejected_without_partial_storage(self):
        token = self.pair()["token"]
        good = self.record("good")
        for bad in (
            {**good, "duration_seconds": -1}, {**good, "package": "../etc"},
            {**good, "started_at_ms": int(time.time() * 1000) + 10**8},
            {**good, "duration_seconds": True}, "text",
        ):
            status, _ = self.call("POST", "/sync/usage", {"records": [good, bad]}, token)
            self.assertEqual(status, 400)
        self.assertFalse(devices.get_mobile_summary()["available"])

    def test_phone_controls_the_shared_focus_session(self):
        token = self.pair()["token"]
        start = {"duration_minutes": 25}
        status, result = self.call("POST", "/sync/session/start", start, token)
        self.assertEqual(status, 201)
        self.assertEqual(result["session"]["type"], "focus")
        self.assertEqual(self.call("POST", "/sync/session/start", start, token)[0], 409)
        self.assertEqual(database.get_active_user_session()["session_type"], "focus")
        self.assertEqual(self.call("POST", "/sync/session/end", {}, token)[0], 200)
        self.assertEqual(self.call("POST", "/sync/session/end", {}, token)[0], 404)

    def test_phone_use_during_focus_is_reported(self):
        noon = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
        conn = database.get_connection()
        conn.execute(
            "INSERT INTO user_sessions (session_type, duration_seconds, started_at, "
            "ends_at, finished_at, status) VALUES ('focus', 1500, ?, ?, ?, 'completed')",
            (noon.isoformat(), (noon + timedelta(minutes=25)).isoformat(),
             (noon + timedelta(minutes=25)).isoformat()),
        )
        conn.commit()
        conn.close()
        device_id, _ = devices.register_device("Phone")
        devices.save_usage(device_id, [
            self.record("a", seconds=120, started=noon - timedelta(minutes=1)),
            self.record("b", seconds=60, started=noon + timedelta(hours=1)),
        ], now_ms=int((noon + timedelta(hours=2)).timestamp() * 1000))
        during = devices.get_mobile_summary(noon + timedelta(hours=2))["during_focus"]
        self.assertEqual(during, {"sessions": 1, "opens": 1, "seconds": 60})

    def test_deletion_and_export_include_phone_data(self):
        device_id, _ = devices.register_device("Phone")
        devices.save_usage(device_id, [self.record()])
        export = database.get_privacy_export_records()
        self.assertEqual(export["mobile_usage"][0]["package"], "com.instagram.android")
        database.delete_activity_history()
        self.assertEqual(database.get_privacy_export_records()["mobile_usage"], [])

    def test_dashboard_pairing_requires_sync_and_gives_a_qr(self):
        client = main.app.test_client()
        with patch.object(device_routes, "sync_server", self.server), \
                patch.object(device_routes, "local_addresses", return_value=["192.168.1.2"]):
            self.assertEqual(client.post("/api/devices/pairing", json={}).status_code, 200)
            self.assertIn("svg", client.post(
                "/api/devices/pairing", json={}).get_json()["qr_svg"])
        with patch.object(device_routes, "sync_server", SyncServer()):
            self.assertEqual(client.post("/api/devices/pairing", json={}).status_code, 409)


if __name__ == "__main__":
    unittest.main()
