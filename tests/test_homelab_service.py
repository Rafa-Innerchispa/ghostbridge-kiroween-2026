"""Tests for ghostbridge.homelab.service private FastAPI read-only endpoints."""

import json
import tempfile
import unittest
from pathlib import Path
try:
    from fastapi.testclient import TestClient
except ImportError:  # the private service is optional; CI and the public site do not install fastapi
    raise unittest.SkipTest("fastapi is not installed; skipping the optional private service tests")

from ghostbridge.homelab.config import validate_config
from ghostbridge.homelab.ledger import open_store, load_events
from ghostbridge.homelab.importer import build_events, parse_time
from ghostbridge.homelab import service

SAMPLE_ZONES = {
    "binary_sensor.test_door": {
        "id": "TDoor",
        "name": "Test Door",
        "kind": "contact",
        "expected_open": [["08:00", "20:00"]],
        "stuck_after_hours": 4,
    },
    "binary_sensor.test_motion": {
        "id": "TMotion",
        "name": "Test Motion",
        "kind": "motion",
    },
}

SAMPLE_ROWS = [
    ("binary_sensor.test_door", "off", parse_time("2026-01-10T12:00:00Z")),
    ("binary_sensor.test_door", "on", parse_time("2026-01-11T06:00:00Z")),
    ("binary_sensor.test_door", "off", parse_time("2026-01-11T06:05:00Z")),
    ("binary_sensor.test_motion", "off", parse_time("2026-01-10T12:00:00Z")),
    ("binary_sensor.test_motion", "on", parse_time("2026-01-10T12:05:00Z")),
    ("binary_sensor.test_motion", "off", parse_time("2026-01-10T12:05:30Z")),
]


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test_homelab.sqlite3"
        self.cfg = validate_config({
            "zones": SAMPLE_ZONES,
            "timezone_offset_hours": -5,
            "db": str(self.db_path),
            "sensor_faults": [],
        })
        self.store = open_store(self.cfg)
        events, stats = build_events(SAMPLE_ROWS, self.cfg["zones"])
        load_events(self.store, events)

        # Inject config and store into service module
        service._cfg = self.cfg
        service._store = self.store
        self.client = TestClient(service.app)

    def tearDown(self):
        service._cfg = None
        service._store = None
        self.store.close()  # Windows cannot delete an open SQLite file
        self.tmp.cleanup()

    def test_health_endpoint(self):
        resp = self.client.get("/api/ghostbridge/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "ok")
        self.assertTrue(data["ledger"]["valid"])
        self.assertGreater(data["ledger"]["checked"], 0)
        self.assertTrue(data["ledger"]["head"])

    def test_sensors_endpoint(self):
        resp = self.client.get("/api/ghostbridge/sensors")
        self.assertEqual(resp.status_code, 200)
        sensors = resp.json()
        self.assertEqual(len(sensors), 2)
        sensor_ids = {s["id"] for s in sensors}
        self.assertEqual(sensor_ids, {"TDoor", "TMotion"})

    def test_events_endpoint(self):
        resp = self.client.get("/api/ghostbridge/events")
        self.assertEqual(resp.status_code, 200)
        events = resp.json()
        self.assertGreater(len(events), 0)
        for e in events:
            self.assertIn("hash", e)
            self.assertIn("seq", e)
            self.assertIn("payload", e)

    def test_incidents_endpoint(self):
        resp = self.client.get("/api/ghostbridge/incidents")
        self.assertEqual(resp.status_code, 200)
        incidents = resp.json()
        self.assertIsInstance(incidents, list)
        self.assertGreater(len(incidents), 0)
        self.assertTrue(any(c["rule"] == "open-outside-schedule" for c in incidents))

    def test_evidence_endpoint_found_and_not_found(self):
        inc_resp = self.client.get("/api/ghostbridge/incidents")
        incidents = inc_resp.json()
        case_id = incidents[0]["id"]

        resp = self.client.get(f"/api/ghostbridge/evidence/{case_id}")
        self.assertEqual(resp.status_code, 200)
        ev = resp.json()
        self.assertEqual(ev["case"]["id"], case_id)
        self.assertTrue(ev["cryptographic_proof"]["chain_valid"])

        bad_resp = self.client.get("/api/ghostbridge/evidence/case:nonexistent")
        self.assertEqual(bad_resp.status_code, 404)

    def test_receipt_endpoint(self):
        inc_resp = self.client.get("/api/ghostbridge/incidents")
        case_id = inc_resp.json()[0]["id"]

        resp = self.client.get(f"/api/ghostbridge/receipts/{case_id}")
        self.assertEqual(resp.status_code, 200)
        receipt = resp.json()
        self.assertEqual(receipt["status"], "VERIFIED")
        self.assertEqual(receipt["type"], "incident_case_receipt")

        bad_resp = self.client.get("/api/ghostbridge/receipts/receipt:unknown")
        self.assertEqual(bad_resp.status_code, 404)

    def test_read_only_post_blocked(self):
        resp = self.client.post("/api/ghostbridge/events", json={"forbidden": True})
        self.assertEqual(resp.status_code, 405)

    def test_live_lab_static_serving(self):
        resp = self.client.get("/live-lab")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/html", resp.headers.get("content-type", ""))

        resp_alias = self.client.get("/live")
        self.assertEqual(resp_alias.status_code, 200)

    def test_source_badges_in_responses(self):
        s_resp = self.client.get("/api/ghostbridge/sensors")
        self.assertEqual(s_resp.status_code, 200)
        sensors = s_resp.json()
        for s in sensors:
            self.assertIn("source", s)
            self.assertIn(s["source"], ("LIVE", "STALE/OFFLINE"))
            self.assertIn("reading_timestamp", s)

        e_resp = self.client.get("/api/ghostbridge/events")
        self.assertEqual(e_resp.status_code, 200)
        events = e_resp.json()
        for e in events:
            self.assertEqual(e.get("source"), "RECORDED")

        i_resp = self.client.get("/api/ghostbridge/incidents")
        self.assertEqual(i_resp.status_code, 200)
        incidents = i_resp.json()
        for inc in incidents:
            self.assertEqual(inc.get("source"), "RECORDED")

    def test_operator_token_authorization(self):
        import os
        # Test without operator token (open by default for loopback dev)
        resp_open = self.client.get("/api/ghostbridge/sensors")
        self.assertEqual(resp_open.status_code, 200)

        # Enforce operator token
        os.environ["GHOSTBRIDGE_OPERATOR_TOKEN"] = "test-secret-operator-token-xyz"
        try:
            # Missing token -> 401
            resp_missing = self.client.get("/api/ghostbridge/sensors")
            self.assertEqual(resp_missing.status_code, 401)

            # Wrong token -> 401
            resp_wrong = self.client.get("/api/ghostbridge/sensors", headers={"X-GhostBridge-Token": "wrong-token"})
            self.assertEqual(resp_wrong.status_code, 401)

            # Valid X-GhostBridge-Token -> 200
            resp_hdr = self.client.get("/api/ghostbridge/sensors", headers={"X-GhostBridge-Token": "test-secret-operator-token-xyz"})
            self.assertEqual(resp_hdr.status_code, 200)

            # Valid Bearer token -> 200
            resp_bearer = self.client.get("/api/ghostbridge/sensors", headers={"Authorization": "Bearer test-secret-operator-token-xyz"})
            self.assertEqual(resp_bearer.status_code, 200)

            # Health check remains open for liveness probe
            resp_health = self.client.get("/api/ghostbridge/health")
            self.assertEqual(resp_health.status_code, 200)
        finally:
            del os.environ["GHOSTBRIDGE_OPERATOR_TOKEN"]
