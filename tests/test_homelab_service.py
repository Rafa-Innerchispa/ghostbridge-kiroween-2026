"""Tests for ghostbridge.homelab.service hardened private FastAPI endpoints."""

import os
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
        events, _ = build_events(SAMPLE_ROWS, self.cfg["zones"])
        load_events(self.store, events)

        self._prev_env = {
            k: os.environ.get(k)
            for k in ("GHOSTBRIDGE_OPERATOR_TOKEN", "GHOSTBRIDGE_OWNER_TOKEN", "GHOSTBRIDGE_HA_URL", "GHOSTBRIDGE_HA_TOKEN")
        }
        self.op_token = "test-operator-token-abc123"
        self.owner_token = "test-owner-token-xyz987"
        os.environ["GHOSTBRIDGE_OPERATOR_TOKEN"] = self.op_token
        os.environ["GHOSTBRIDGE_OWNER_TOKEN"] = self.owner_token
        os.environ.pop("GHOSTBRIDGE_HA_URL", None)
        os.environ.pop("GHOSTBRIDGE_HA_TOKEN", None)
        self.hdr = {"X-GhostBridge-Token": self.op_token}

        service._cfg = self.cfg
        service._store = self.store
        service._action_store = None
        service._ha_client_factory = None
        service._reset_rate_limits()
        self.client = TestClient(service.app)

    def tearDown(self):
        service._cfg = None
        service._store = None
        service._action_store = None
        service._ha_client_factory = None
        service._reset_rate_limits()
        for k, v in self._prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.store.close()
        self.tmp.cleanup()

    def test_livez_unauthenticated_minimal(self):
        resp = self.client.get("/livez")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"status": "ok"})

    def test_health_endpoints_require_auth(self):
        for ep in ("/api/ghostbridge/health", "/health", "/api/status"):
            unauth = self.client.get(ep)
            self.assertEqual(unauth.status_code, 401, ep)
            auth = self.client.get(ep, headers=self.hdr)
            self.assertEqual(auth.status_code, 200, ep)
            data = auth.json()
            self.assertEqual(data["status"], "ok")
            self.assertTrue(data["ledger"]["valid"])
            self.assertGreater(data["ledger"]["checked"], 0)
            self.assertTrue(data["security"]["fail_closed"])

    def test_sensors_endpoint(self):
        resp = self.client.get("/api/ghostbridge/sensors", headers=self.hdr)
        self.assertEqual(resp.status_code, 200)
        sensors = resp.json()
        self.assertEqual(len(sensors), 2)
        self.assertEqual({s["id"] for s in sensors}, {"TDoor", "TMotion"})
        for s in sensors:
            self.assertIn("live_state", s)
            self.assertIn("source", s)
            self.assertIn(s["source"], ("LIVE", "STALE", "OFFLINE"))

    def test_events_endpoint(self):
        resp = self.client.get("/api/ghostbridge/events", headers=self.hdr)
        self.assertEqual(resp.status_code, 200)
        events = resp.json()
        self.assertGreater(len(events), 0)
        for e in events:
            self.assertIn("hash", e)
            self.assertIn("seq", e)
            self.assertEqual(e.get("source"), "RECORDED")

    def test_incidents_endpoint(self):
        resp = self.client.get("/api/ghostbridge/incidents", headers=self.hdr)
        self.assertEqual(resp.status_code, 200)
        incidents = resp.json()
        self.assertGreater(len(incidents), 0)
        self.assertTrue(any(c["rule"] == "open-outside-schedule" for c in incidents))

    def test_evidence_endpoint_found_and_not_found(self):
        incidents = self.client.get("/api/ghostbridge/incidents", headers=self.hdr).json()
        case_id = incidents[0]["id"]
        resp = self.client.get(f"/api/ghostbridge/evidence/{case_id}", headers=self.hdr)
        self.assertEqual(resp.status_code, 200)
        ev = resp.json()
        self.assertEqual(ev["case"]["id"], case_id)
        self.assertTrue(ev["cryptographic_proof"]["chain_valid"])

        bad_resp = self.client.get("/api/ghostbridge/evidence/case:nonexistent", headers=self.hdr)
        self.assertEqual(bad_resp.status_code, 404)

    def test_receipt_endpoint(self):
        incidents = self.client.get("/api/ghostbridge/incidents", headers=self.hdr).json()
        case_id = incidents[0]["id"]
        resp = self.client.get(f"/api/ghostbridge/receipts/{case_id}", headers=self.hdr)
        self.assertEqual(resp.status_code, 200)
        receipt = resp.json()
        self.assertEqual(receipt["status"], "VERIFIED")
        self.assertEqual(receipt["type"], "incident_case_receipt")

        bad_resp = self.client.get("/api/ghostbridge/receipts/receipt:unknown", headers=self.hdr)
        self.assertEqual(bad_resp.status_code, 404)

    def test_read_only_post_blocked(self):
        resp = self.client.post("/api/ghostbridge/events", headers=self.hdr, json={"forbidden": True})
        self.assertEqual(resp.status_code, 405)

    def test_live_lab_static_serving(self):
        resp = self.client.get("/live-lab")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/html", resp.headers.get("content-type", ""))
        self.assertEqual(self.client.get("/live").status_code, 200)

    def test_operator_token_authorization_and_fail_closed(self):
        # Missing token -> 401
        self.assertEqual(self.client.get("/api/ghostbridge/sensors").status_code, 401)
        # Wrong token -> 401
        self.assertEqual(
            self.client.get("/api/ghostbridge/sensors", headers={"X-GhostBridge-Token": "wrong"}).status_code,
            401,
        )
        # Token in URL -> 400
        self.assertEqual(
            self.client.get(f"/api/ghostbridge/sensors?token={self.op_token}").status_code,
            400,
        )
        # Valid Bearer -> 200
        self.assertEqual(
            self.client.get("/api/ghostbridge/sensors", headers={"Authorization": f"Bearer {self.op_token}"}).status_code,
            200,
        )
        # Missing server tokens -> fail closed 503 (never fail-open!)
        os.environ.pop("GHOSTBRIDGE_OPERATOR_TOKEN", None)
        os.environ.pop("GHOSTBRIDGE_OWNER_TOKEN", None)
        self.assertEqual(self.client.get("/api/ghostbridge/sensors").status_code, 503)
        self.assertEqual(self.client.get("/api/ghostbridge/health").status_code, 503)
