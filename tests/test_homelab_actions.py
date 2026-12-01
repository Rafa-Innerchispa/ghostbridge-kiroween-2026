"""Security and functional tests for GhostBridge Action Requests & Owner Approval Gate.

- ActionStoreCoreTests uses Python stdlib only and always runs in CI (without FastAPI).
- ActionServiceSecurityTests runs HTTP-level security tests when FastAPI is installed.
"""

import concurrent.futures
import os
import contextlib
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from ghostbridge.homelab.actions import ActionStore, ConflictError, verify_receipt

try:
    from fastapi.testclient import TestClient
    from ghostbridge.homelab.config import validate_config
    from ghostbridge.homelab.ledger import open_store
    from ghostbridge.homelab import service

    HAS_FASTAPI = True
except ImportError:
    HAS_FASTAPI = False


class FakeHAClient:
    """In-memory Home Assistant test double for deterministic actuator tests."""

    def __init__(self, allowed_lights=(), fail_light=False, stuck_state=False):
        self._lights = set(allowed_lights)
        self.state_map = {light: "off" for light in self._lights}
        self.commands_received = []
        self.fail_light = fail_light
        self.stuck_state = stuck_state
        self._lock = threading.Lock()

    def ping(self):
        return {"message": "API running."}

    def snapshot(self, entities):
        return [
            {"entity_id": e, "state": self.state_map.get(e, "off"), "last_changed": "2026-01-01T00:00:00Z"}
            for e in entities
        ]

    def state(self, entity_id):
        return {"entity_id": entity_id, "state": self.state_map.get(entity_id, "unknown")}

    def light(self, entity_id, on, confirm=False):
        if entity_id not in self._lights:
            raise ValueError(f"{entity_id!r} not in allowed_lights")
        if not confirm:
            return {"dry_run": True}
        if self.fail_light:
            raise RuntimeError("Simulated Home Assistant network error")
        with self._lock:
            self.commands_received.append((entity_id, bool(on)))
            if not self.stuck_state:
                self.state_map[entity_id] = "on" if on else "off"
        return {"dry_run": False, "sent": True, "entity_id": entity_id, "on": bool(on)}


class ActionStoreCoreTests(unittest.TestCase):
    """Stdlib-only tests for ActionStore invariants (runs in GitHub CI without FastAPI)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "actions_core.sqlite3"
        self.allowed_light = "light.demo_desk_lamp"
        self.store = ActionStore(str(self.db_path))
        self.fake_ha = FakeHAClient(allowed_lights=[self.allowed_light])

    def tearDown(self):
        self.tmp.cleanup()

    def test_ttl_policy_strict_rejection_no_silent_clamping(self):
        for bad_ttl in (0, -1, -120, 121, 3600, True, "60"):
            with self.assertRaises(ValueError, msg=f"Expected rejection for ttl={bad_ttl!r}"):
                self.store.create_request(
                    entity_id=self.allowed_light,
                    action="turn_on",
                    requestor="operator",
                    ttl_seconds=bad_ttl,
                    allowed_lights={self.allowed_light},
                )
        # Boundary values 1 and 120 must succeed
        req = self.store.create_request(
            entity_id=self.allowed_light,
            action="turn_on",
            requestor="operator",
            ttl_seconds=120,
            allowed_lights={self.allowed_light},
        )
        self.assertEqual(req["ttl_seconds"], 120)
        self.assertEqual(req["status"], "PENDING_APPROVAL")

    def test_disallowed_entities_and_non_light_domains_rejected(self):
        for bad_entity in (
            "alarm_control_panel.main",
            "lock.front_door",
            "switch.breaker",
            "cover.garage",
            "light.unlisted_lamp",
            "",
        ):
            with self.assertRaises(ValueError):
                self.store.create_request(
                    entity_id=bad_entity,
                    action="turn_on",
                    requestor="operator",
                    allowed_lights={self.allowed_light},
                )

    def test_disallowed_actions_rejected(self):
        for bad_action in ("toggle", "flash", "homeassistant.restart", ""):
            with self.assertRaises(ValueError):
                self.store.create_request(
                    entity_id=self.allowed_light,
                    action=bad_action,
                    requestor="operator",
                    allowed_lights={self.allowed_light},
                )

    def test_duplicate_active_request_conflict_and_idempotency(self):
        r1 = self.store.create_request(
            entity_id=self.allowed_light,
            action="turn_on",
            requestor="operator",
            idempotency_key="idem-key-1",
            allowed_lights={self.allowed_light},
        )
        # Same idempotency key returns identical pending request without duplicate row
        r1_replay = self.store.create_request(
            entity_id=self.allowed_light,
            action="turn_on",
            requestor="operator",
            idempotency_key="idem-key-1",
            allowed_lights={self.allowed_light},
        )
        self.assertEqual(r1_replay["request_id"], r1["request_id"])
        self.assertTrue(r1_replay.get("idempotent_replay"))

        # Distinct concurrent request on same entity is rejected with ConflictError
        with self.assertRaises(ConflictError):
            self.store.create_request(
                entity_id=self.allowed_light,
                action="turn_off",
                requestor="operator",
                allowed_lights={self.allowed_light},
            )

    def test_concurrent_double_approval_executes_at_most_once(self):
        req = self.store.create_request(
            entity_id=self.allowed_light,
            action="turn_on",
            requestor="operator",
            ttl_seconds=60,
            allowed_lights={self.allowed_light},
        )
        req_id = req["request_id"]

        def _try_approve():
            return self.store.approve_and_execute(
                request_id=req_id,
                approver="verified_owner",
                ha_client=self.fake_ha,
                allowed_lights={self.allowed_light},
                post_read_delay=0.0,
            )

        successes = []
        conflicts = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            futs = [pool.submit(_try_approve) for _ in range(5)]
            for f in futs:
                try:
                    successes.append(f.result())
                except ConflictError:
                    conflicts.append(True)

        self.assertEqual(len(successes), 1)
        self.assertEqual(len(conflicts), 4)
        self.assertEqual(len(self.fake_ha.commands_received), 1)
        self.assertTrue(verify_receipt(successes[0]))
        self.assertEqual(successes[0]["prior_state"], "off")
        self.assertEqual(successes[0]["post_state"], "on")
        self.assertTrue(successes[0]["physical_match"])

    def test_approval_binding_mismatch_rejected(self):
        req = self.store.create_request(
            entity_id=self.allowed_light,
            action="turn_on",
            requestor="operator",
            allowed_lights={self.allowed_light},
        )
        with self.assertRaises(ValueError):
            self.store.approve_and_execute(
                request_id=req["request_id"],
                approver="verified_owner",
                ha_client=self.fake_ha,
                allowed_lights={self.allowed_light},
                expected_nonce="wrong-nonce",
                post_read_delay=0.0,
            )
        with self.assertRaises(ValueError):
            self.store.approve_and_execute(
                request_id=req["request_id"],
                approver="verified_owner",
                ha_client=self.fake_ha,
                allowed_lights={self.allowed_light},
                expected_action="turn_off",
                post_read_delay=0.0,
            )
        # Still untouched (zero HA commands)
        self.assertEqual(len(self.fake_ha.commands_received), 0)

    def test_expired_request_rejected(self):
        req = self.store.create_request(
            entity_id=self.allowed_light,
            action="turn_on",
            requestor="operator",
            ttl_seconds=5,
            allowed_lights={self.allowed_light},
        )
        with contextlib.closing(sqlite3.connect(str(self.db_path))) as conn, conn:
            conn.execute(
                "UPDATE action_requests SET expires_at = ? WHERE request_id = ?",
                ("2020-01-01T00:00:00+00:00", req["request_id"]),
            )
            conn.commit()
        with self.assertRaises(ValueError):
            self.store.approve_and_execute(
                request_id=req["request_id"],
                approver="verified_owner",
                ha_client=self.fake_ha,
                allowed_lights={self.allowed_light},
                post_read_delay=0.0,
            )
        self.assertEqual(len(self.fake_ha.commands_received), 0)

    def test_ha_failure_and_unverified_post_state_never_claim_success(self):
        req1 = self.store.create_request(
            entity_id=self.allowed_light,
            action="turn_on",
            requestor="operator",
            allowed_lights={self.allowed_light},
        )
        ha_fail = FakeHAClient(allowed_lights=[self.allowed_light], fail_light=True)
        rcpt1 = self.store.approve_and_execute(
            request_id=req1["request_id"],
            approver="verified_owner",
            ha_client=ha_fail,
            allowed_lights={self.allowed_light},
            post_read_delay=0.0,
        )
        self.assertEqual(rcpt1["status"], "EXECUTION_FAILED")
        self.assertFalse(rcpt1["physical_match"])
        self.assertTrue(verify_receipt(rcpt1))

        req2 = self.store.create_request(
            entity_id=self.allowed_light,
            action="turn_on",
            requestor="operator",
            allowed_lights={self.allowed_light},
        )
        ha_stuck = FakeHAClient(allowed_lights=[self.allowed_light], stuck_state=True)
        rcpt2 = self.store.approve_and_execute(
            request_id=req2["request_id"],
            approver="verified_owner",
            ha_client=ha_stuck,
            allowed_lights={self.allowed_light},
            post_read_delay=0.0,
        )
        self.assertEqual(rcpt2["status"], "EXECUTION_UNVERIFIED")
        self.assertFalse(rcpt2["physical_match"])
        self.assertTrue(verify_receipt(rcpt2))

    def test_rejection_and_crashed_execution_recovery(self):
        req = self.store.create_request(
            entity_id=self.allowed_light,
            action="turn_on",
            requestor="operator",
            allowed_lights={self.allowed_light},
        )
        rej = self.store.reject_request(req["request_id"], approver="verified_owner", reason="Denied")
        self.assertEqual(rej["status"], "REJECTED_BY_OWNER")
        self.assertTrue(verify_receipt(rej))
        with self.assertRaises(ConflictError):
            self.store.approve_and_execute(
                request_id=req["request_id"],
                approver="verified_owner",
                ha_client=self.fake_ha,
                allowed_lights={self.allowed_light},
                post_read_delay=0.0,
            )

        # Simulate crashed process leaving an old EXECUTING row
        req2 = self.store.create_request(
            entity_id=self.allowed_light,
            action="turn_off",
            requestor="operator",
            allowed_lights={self.allowed_light},
        )
        with contextlib.closing(sqlite3.connect(str(self.db_path))) as conn, conn:
            conn.execute(
                "UPDATE action_requests SET status = 'EXECUTING', resolved_at = ? WHERE request_id = ?",
                ("2020-01-01T00:00:00+00:00", req2["request_id"]),
            )
            conn.commit()
        recovered = self.store.reconcile_interrupted_executions()
        self.assertEqual(recovered, 1)
        row = self.store.get_request(req2["request_id"])
        self.assertEqual(row["status"], "EXECUTION_INTERRUPTED")
        self.assertTrue(row["receipt_hash"])


@unittest.skipUnless(HAS_FASTAPI, "fastapi is not installed; skipping HTTP security tests")
class ActionServiceSecurityTests(unittest.TestCase):
    """Negative and positive HTTP security tests for GhostBridge Owner Gate."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test_actions_http.sqlite3"
        self.allowed_light = "light.allowed_test_light"
        self.cfg = validate_config({
            "zones": {
                "binary_sensor.test_door": {
                    "id": "TDoor",
                    "name": "Test Door",
                    "kind": "contact",
                }
            },
            "allowed_lights": [self.allowed_light],
            "timezone_offset_hours": -5,
            "db": str(self.db_path),
            "sensor_faults": [],
        })
        self.store = open_store(self.cfg)
        self.action_store = ActionStore(str(self.db_path))
        self.fake_ha = FakeHAClient(allowed_lights=[self.allowed_light])

        self._prev_env = {
            k: os.environ.get(k)
            for k in ("GHOSTBRIDGE_OPERATOR_TOKEN", "GHOSTBRIDGE_OWNER_TOKEN", "GHOSTBRIDGE_ENFORCE_AUTH")
        }
        self.op_token = "op-secret-token-12345"
        self.owner_token = "owner-secret-token-99999"
        os.environ["GHOSTBRIDGE_OPERATOR_TOKEN"] = self.op_token
        os.environ["GHOSTBRIDGE_OWNER_TOKEN"] = self.owner_token

        service._cfg = self.cfg
        service._store = self.store
        service._action_store = self.action_store
        service._ha_client_factory = lambda allowed_lights=(), timeout=4: self.fake_ha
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

    def test_fail_closed_with_no_tokens_even_if_enforce_auth_zero(self):
        os.environ.pop("GHOSTBRIDGE_OPERATOR_TOKEN", None)
        os.environ.pop("GHOSTBRIDGE_OWNER_TOKEN", None)
        os.environ["GHOSTBRIDGE_ENFORCE_AUTH"] = "0"
        self.assertEqual(self.client.get("/api/ghostbridge/sensors").status_code, 503)
        self.assertEqual(self.client.get("/api/ghostbridge/health").status_code, 503)
        self.assertEqual(
            self.client.post(
                "/api/ghostbridge/actions/light/requests",
                json={"entity_id": self.allowed_light, "action": "turn_on"},
            ).status_code,
            503,
        )

    def test_missing_owner_token_and_spoofed_role_header_fail_closed(self):
        # Create valid pending request as operator
        r = self.client.post(
            "/api/ghostbridge/actions/light/requests",
            headers={"X-GhostBridge-Token": self.op_token},
            json={"entity_id": self.allowed_light, "action": "turn_on", "ttl_seconds": 60},
        )
        self.assertEqual(r.status_code, 201)
        req_id = r.json()["request_id"]

        # Remove owner token -> even with operator token + spoofed X-GhostBridge-Role: owner MUST FAIL CLOSED (503)
        os.environ.pop("GHOSTBRIDGE_OWNER_TOKEN", None)
        resp = self.client.post(
            f"/api/ghostbridge/actions/{req_id}/approve",
            headers={"X-GhostBridge-Token": self.op_token, "X-GhostBridge-Role": "owner"},
        )
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(len(self.fake_ha.commands_received), 0)

    def test_operator_cannot_elevate_to_owner_with_spoofed_header(self):
        r = self.client.post(
            "/api/ghostbridge/actions/light/requests",
            headers={"X-GhostBridge-Token": self.op_token},
            json={"entity_id": self.allowed_light, "action": "turn_on", "ttl_seconds": 60},
        )
        req_id = r.json()["request_id"]

        resp = self.client.post(
            f"/api/ghostbridge/actions/{req_id}/approve",
            headers={"X-GhostBridge-Token": self.op_token, "X-GhostBridge-Role": "owner"},
        )
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(len(self.fake_ha.commands_received), 0)

    def test_colliding_operator_and_owner_tokens_rejected_fail_closed(self):
        os.environ["GHOSTBRIDGE_OWNER_TOKEN"] = self.op_token
        resp = self.client.get("/api/ghostbridge/sensors", headers={"X-GhostBridge-Token": self.op_token})
        self.assertEqual(resp.status_code, 503)

    def test_url_token_rejected_with_400_on_all_routes(self):
        for path in ("/api/ghostbridge/health", "/api/ghostbridge/sensors", "/api/ghostbridge/actions"):
            resp = self.client.get(f"{path}?token={self.op_token}")
            self.assertEqual(resp.status_code, 400, path)

    def test_csrf_cross_origin_post_rejected(self):
        resp = self.client.post(
            "/api/ghostbridge/actions/light/requests",
            headers={"X-GhostBridge-Token": self.op_token, "Origin": "https://evil.example"},
            json={"entity_id": self.allowed_light, "action": "turn_on", "ttl_seconds": 60},
        )
        self.assertEqual(resp.status_code, 403)

    def test_http_ttl_over_120_and_zero_rejected(self):
        for bad_ttl in (0, -5, 121, 3600):
            resp = self.client.post(
                "/api/ghostbridge/actions/light/requests",
                headers={"X-GhostBridge-Token": self.op_token},
                json={"entity_id": self.allowed_light, "action": "turn_on", "ttl_seconds": bad_ttl},
            )
            self.assertEqual(resp.status_code, 400, f"Expected 400 for ttl={bad_ttl}")

    def test_full_http_owner_approval_and_replay_rejection(self):
        create = self.client.post(
            "/api/ghostbridge/actions/light/requests",
            headers={"X-GhostBridge-Token": self.op_token},
            json={"entity_id": self.allowed_light, "action": "turn_on", "ttl_seconds": 90},
        )
        self.assertEqual(create.status_code, 201)
        data = create.json()
        req_id = data["request_id"]
        nonce = data["nonce"]

        # Approve with verified owner token + explicit binding
        approve = self.client.post(
            f"/api/ghostbridge/actions/{req_id}/approve",
            headers={"X-GhostBridge-Token": self.owner_token, "X-GhostBridge-Actor": "verified_owner"},
            json={"entity_id": self.allowed_light, "action": "turn_on", "nonce": nonce},
        )
        self.assertEqual(approve.status_code, 200)
        rcpt = approve.json()
        self.assertEqual(rcpt["status"], "APPROVED_AND_EXECUTED")
        self.assertTrue(rcpt["physical_match"])
        self.assertEqual(rcpt["prior_state"], "off")
        self.assertEqual(rcpt["post_state"], "on")
        self.assertTrue(verify_receipt(rcpt))

        # Replay approval -> 409 Conflict
        replay = self.client.post(
            f"/api/ghostbridge/actions/{req_id}/approve",
            headers={"X-GhostBridge-Token": self.owner_token},
        )
        self.assertEqual(replay.status_code, 409)
        self.assertEqual(len(self.fake_ha.commands_received), 1)
