"""GhostBridge Home Lab - Action Requests & Owner Approval Engine.

Implements strict Owner Gate for physical actuator control using stdlib only:
- Allowlisted light entities only (light.turn_on / light.turn_off).
- Immutable pending requests with strict TTL (1 <= ttl_seconds <= 120), nonce, correlation ID.
- Duplicate/concurrent active request prevention and idempotency support.
- Single-use, non-transferable atomic Compare-And-Swap approval with optional entity/action/nonce binding.
- Pre- and post-actuation physical state observation via Home Assistant.
- Cryptographic SHA-256 verifiable receipts for approvals, rejections, cancellations, and failures.
- Best-effort owner notification via private ntfy channel (notification != approval).
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import os
import secrets
import contextlib
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Iterable, List, Optional

MIN_TTL_SECONDS = 1
MAX_TTL_SECONDS = 120
EXECUTING_STALE_SECONDS = 60


class ConflictError(RuntimeError):
    """Raised when an action request conflicts with an active or already-resolved request."""


def _now_dt() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _now_iso() -> str:
    return _now_dt().isoformat()


def compute_receipt_hash(receipt_payload: Dict[str, Any]) -> str:
    """Computes canonical SHA-256 digest of a receipt payload (excluding receipt_hash)."""
    body = {k: v for k, v in receipt_payload.items() if k != "receipt_hash"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def verify_receipt(receipt_payload: Dict[str, Any]) -> bool:
    """Independently verifies a cryptographic action receipt hash in constant time."""
    provided = str(receipt_payload.get("receipt_hash") or "")
    if len(provided) != 64:
        return False
    expected = compute_receipt_hash(receipt_payload)
    return hmac.compare_digest(provided, expected)


def notify_owner_ntfy(record: Dict[str, Any]) -> Dict[str, Any]:
    """Best-effort private ntfy notification for owner awareness.

    IMPORTANT: Receiving or delivering an ntfy alert NEVER constitutes approval.
    No tokens or secrets are included in the notification body.
    """
    ntfy_url = os.environ.get("GHOSTBRIDGE_NTFY_URL", "").strip().rstrip("/")
    ntfy_topic = os.environ.get("GHOSTBRIDGE_NTFY_TOPIC", "").strip().lstrip("/")
    if not ntfy_url or not ntfy_topic:
        return {"sent": False, "reason": "ntfy_not_configured"}

    endpoint = f"{ntfy_url}/{ntfy_topic}"
    msg = (
        f"GhostBridge Owner Approval Required (NOT auto-approved)\n"
        f"Request ID: {record['request_id']}\n"
        f"Correlation: {record['correlation_id']}\n"
        f"Device: {record['entity_id']}\n"
        f"Action: light.{record['action']}\n"
        f"Requestor: {record['requestor']}\n"
        f"Expires: {record['expires_at']} (TTL {record['ttl_seconds']}s)\n"
        f"Nonce: {record['nonce'][:12]}..."
    )
    req = urllib.request.Request(
        endpoint,
        data=msg.encode("utf-8"),
        method="POST",
        headers={
            "Title": f"GhostBridge Approval Needed: {record['entity_id']}",
            "Priority": "high",
            "Tags": "bulb,lock",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            return {"sent": True, "status": resp.status}
    except Exception as exc:
        return {"sent": False, "reason": type(exc).__name__}


class ActionStore:
    """Thread-safe SQLite store for owner-gated action requests and cryptographic receipts."""

    def __init__(self, db_path: str):
        self._path = str(db_path)
        self._lock = threading.Lock()
        self._init_db()

    @contextlib.contextmanager
    def _conn(self):
        """Commit on success, roll back on error, and always close. `with sqlite3.connect()` alone never closes the file,
        which leaks one handle per call and blocks deleting the database on Windows."""
        conn = self._get_conn()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init_db(self) -> None:
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS action_requests (
                    request_id TEXT PRIMARY KEY,
                    correlation_id TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    requestor TEXT NOT NULL,
                    ttl_seconds INTEGER NOT NULL,
                    nonce TEXT NOT NULL,
                    idempotency_key TEXT,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    resolved_at TEXT,
                    approver TEXT,
                    prior_state TEXT,
                    post_state TEXT,
                    physical_match INTEGER,
                    receipt_hash TEXT,
                    receipt_json TEXT
                )
                """
            )
            # Safe schema migration for existing DBs created before idempotency_key column
            cols = {r[1] for r in conn.execute("PRAGMA table_info(action_requests)").fetchall()}
            if "idempotency_key" not in cols:
                conn.execute("ALTER TABLE action_requests ADD COLUMN idempotency_key TEXT")
            conn.commit()
        self.reconcile_interrupted_executions()

    def _expire_stale_pending(self, conn: sqlite3.Connection, now_iso: str) -> int:
        cur = conn.execute(
            """
            UPDATE action_requests
            SET status = 'EXPIRED'
            WHERE status = 'PENDING_APPROVAL' AND expires_at < ?
            """,
            (now_iso,),
        )
        return cur.rowcount

    def reconcile_interrupted_executions(self) -> int:
        """Marks stuck EXECUTING rows (e.g., after process crash) as EXECUTION_INTERRUPTED with receipt."""
        now_dt = _now_dt()
        now_iso = now_dt.isoformat()
        cutoff_iso = (now_dt - datetime.timedelta(seconds=EXECUTING_STALE_SECONDS)).isoformat()
        reconciled = 0
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                """
                SELECT * FROM action_requests
                WHERE status = 'EXECUTING' AND (resolved_at IS NULL OR resolved_at < ?)
                """,
                (cutoff_iso,),
            ).fetchall()
            for r in rows:
                req = dict(r)
                receipt = {
                    "receipt_id": f"rcpt_intr_{req['request_id']}",
                    "request_id": req["request_id"],
                    "correlation_id": req["correlation_id"],
                    "entity_id": req["entity_id"],
                    "action": req["action"],
                    "approver": req.get("approver") or "unknown",
                    "interrupted_detected_at": now_iso,
                    "status": "EXECUTION_INTERRUPTED",
                    "reason": "Process restart or crash detected during active execution window",
                }
                rhash = compute_receipt_hash(receipt)
                receipt["receipt_hash"] = rhash
                canonical = json.dumps(receipt, sort_keys=True, separators=(",", ":"))
                conn.execute(
                    """
                    UPDATE action_requests
                    SET status = 'EXECUTION_INTERRUPTED', receipt_hash = ?, receipt_json = ?
                    WHERE request_id = ? AND status = 'EXECUTING'
                    """,
                    (rhash, canonical, req["request_id"]),
                )
                reconciled += 1
            if reconciled:
                conn.commit()
        return reconciled

    def create_request(
        self,
        entity_id: str,
        action: str,
        requestor: str,
        correlation_id: str = "",
        ttl_seconds: int = 120,
        allowed_lights: Optional[Iterable[str]] = None,
        idempotency_key: Optional[str] = None,
        notify_owner: bool = False,
    ) -> Dict[str, Any]:
        """Creates an immutable pending action request without executing any physical command."""
        if not isinstance(entity_id, str) or not entity_id.strip():
            raise ValueError("entity_id must be a non-empty string")
        entity_clean = entity_id.strip()
        if not entity_clean.startswith("light."):
            raise ValueError(f"Only light.* entities are permitted; rejected {entity_clean!r}")

        allowed = {str(x).strip() for x in (allowed_lights or []) if str(x).strip().startswith("light.")}
        if entity_clean not in allowed:
            raise ValueError(f"Entity {entity_clean!r} is not on the allowed_lights list")

        if not isinstance(action, str):
            raise ValueError("action must be a string")
        action_norm = action.strip().lower()
        if action_norm in ("on", "turn_on", "light.turn_on"):
            action_clean = "turn_on"
        elif action_norm in ("off", "turn_off", "light.turn_off"):
            action_clean = "turn_off"
        else:
            raise ValueError(f"Invalid action {action!r}. Permitted actions: turn_on, turn_off")

        # Strict TTL validation: reject <=0 or >120 without silent clamping
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int):
            raise ValueError(f"ttl_seconds must be an integer between {MIN_TTL_SECONDS} and {MAX_TTL_SECONDS}")
        if ttl_seconds < MIN_TTL_SECONDS or ttl_seconds > MAX_TTL_SECONDS:
            raise ValueError(
                f"ttl_seconds={ttl_seconds} violates security policy: must be between {MIN_TTL_SECONDS} and {MAX_TTL_SECONDS} seconds"
            )

        now = _now_dt()
        now_iso = now.isoformat()
        expires = now + datetime.timedelta(seconds=ttl_seconds)
        idem = (idempotency_key or "").strip() or None
        corr_id = (correlation_id or "").strip() or f"GB-ACT-{secrets.token_hex(4)}"
        req_actor = (requestor or "").strip() or "operator"

        with self._lock, self._conn() as conn:
            self._expire_stale_pending(conn, now_iso)

            # Idempotent replay check for matching active pending request
            if idem:
                existing_idem = conn.execute(
                    """
                    SELECT * FROM action_requests
                    WHERE idempotency_key = ? AND entity_id = ? AND action = ? AND status = 'PENDING_APPROVAL' AND expires_at >= ?
                    """,
                    (idem, entity_clean, action_clean, now_iso),
                ).fetchone()
                if existing_idem:
                    conn.commit()
                    rec = dict(existing_idem)
                    rec["idempotent_replay"] = True
                    return rec

            # Reject duplicate/conflicting active request for the same entity
            active = conn.execute(
                """
                SELECT request_id, action, status, expires_at FROM action_requests
                WHERE entity_id = ? AND status IN ('PENDING_APPROVAL', 'EXECUTING') AND (status = 'EXECUTING' OR expires_at >= ?)
                """,
                (entity_clean, now_iso),
            ).fetchone()
            if active:
                conn.commit()
                raise ConflictError(
                    f"Active request {active['request_id']} ({active['status']}) already exists for {entity_clean}; resolve or wait for expiry before creating another."
                )

            request_id = f"act_req_{secrets.token_hex(8)}"
            nonce = secrets.token_hex(16)
            record = {
                "request_id": request_id,
                "correlation_id": corr_id,
                "entity_id": entity_clean,
                "action": action_clean,
                "expected_state": "on" if action_clean == "turn_on" else "off",
                "requestor": req_actor,
                "ttl_seconds": ttl_seconds,
                "nonce": nonce,
                "idempotency_key": idem,
                "status": "PENDING_APPROVAL",
                "created_at": now_iso,
                "expires_at": expires.isoformat(),
                "resolved_at": None,
                "approver": None,
                "prior_state": None,
                "post_state": None,
                "physical_match": None,
                "receipt_hash": None,
                "receipt_json": None,
            }

            conn.execute(
                """
                INSERT INTO action_requests (
                    request_id, correlation_id, entity_id, action, requestor,
                    ttl_seconds, nonce, idempotency_key, status, created_at, expires_at,
                    resolved_at, approver, prior_state, post_state,
                    physical_match, receipt_hash, receipt_json
                ) VALUES (
                    :request_id, :correlation_id, :entity_id, :action, :requestor,
                    :ttl_seconds, :nonce, :idempotency_key, :status, :created_at, :expires_at,
                    :resolved_at, :approver, :prior_state, :post_state,
                    :physical_match, :receipt_hash, :receipt_json
                )
                """,
                record,
            )
            conn.commit()

        if notify_owner:
            record["owner_notification"] = notify_owner_ntfy(record)

        return record

    def list_requests(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Lists requests, automatically expiring stale pending ones."""
        now_iso = _now_iso()
        with self._lock, self._conn() as conn:
            self._expire_stale_pending(conn, now_iso)
            conn.commit()
            rows = conn.execute(
                "SELECT * FROM action_requests ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_request(self, request_id: str) -> Optional[Dict[str, Any]]:
        now_iso = _now_iso()
        with self._lock, self._conn() as conn:
            self._expire_stale_pending(conn, now_iso)
            conn.commit()
            row = conn.execute("SELECT * FROM action_requests WHERE request_id = ?", (request_id,)).fetchone()
            return dict(row) if row else None

    def approve_and_execute(
        self,
        request_id: str,
        approver: str,
        ha_client: Any,
        allowed_lights: Optional[Iterable[str]] = None,
        expected_entity_id: Optional[str] = None,
        expected_action: Optional[str] = None,
        expected_nonce: Optional[str] = None,
        post_read_delay: float = 0.3,
    ) -> Dict[str, Any]:
        """Atomically approves request and executes the verified physical command via Home Assistant."""
        now_iso = _now_iso()
        allowed = {str(x).strip() for x in (allowed_lights or []) if str(x).strip().startswith("light.")}

        with self._lock, self._conn() as conn:
            self._expire_stale_pending(conn, now_iso)
            row = conn.execute("SELECT * FROM action_requests WHERE request_id = ?", (request_id,)).fetchone()
            if not row:
                conn.commit()
                raise KeyError(f"Action request {request_id!r} not found")
            req_pre = dict(row)

            # Verify explicit approval bindings when provided
            if expected_entity_id is not None and req_pre["entity_id"] != expected_entity_id.strip():
                conn.commit()
                raise ValueError("Approval binding mismatch: entity_id does not match pending request")
            if expected_action is not None:
                norm = expected_action.strip().lower().replace("light.", "")
                if norm in ("on", "turn_on"):
                    norm = "turn_on"
                elif norm in ("off", "turn_off"):
                    norm = "turn_off"
                if req_pre["action"] != norm:
                    conn.commit()
                    raise ValueError("Approval binding mismatch: action does not match pending request")
            if expected_nonce is not None and not hmac.compare_digest(str(req_pre["nonce"]), str(expected_nonce)):
                conn.commit()
                raise ValueError("Approval binding mismatch: nonce does not match pending request")

            # Verify entity is STILL in allowlist BEFORE transitioning state
            if req_pre["entity_id"] not in allowed:
                conn.commit()
                raise ValueError(f"Entity {req_pre['entity_id']!r} is no longer on the allowed_lights list")

            # Atomic CAS: PENDING_APPROVAL -> EXECUTING
            cur = conn.execute(
                """
                UPDATE action_requests
                SET status = 'EXECUTING', resolved_at = ?, approver = ?
                WHERE request_id = ? AND status = 'PENDING_APPROVAL' AND expires_at >= ?
                """,
                (now_iso, approver, request_id, now_iso),
            )
            conn.commit()
            if cur.rowcount == 0:
                st = req_pre.get("status")
                if st == "EXPIRED" or req_pre.get("expires_at", "") < now_iso:
                    raise ValueError(f"Action request {request_id!r} has expired")
                if st in ("APPROVED_AND_EXECUTED", "EXECUTING", "EXECUTION_UNVERIFIED", "EXECUTION_FAILED"):
                    raise ConflictError(f"Action request {request_id!r} was already consumed (status={st})")
                if st in ("REJECTED_BY_OWNER", "CANCELLED_SECURITY_POLICY"):
                    raise ConflictError(f"Action request {request_id!r} cannot be approved (status={st})")
                raise ConflictError(f"Cannot approve request in status {st!r}")

            req = dict(conn.execute("SELECT * FROM action_requests WHERE request_id = ?", (request_id,)).fetchone())

        entity_id = req["entity_id"]
        action = req["action"]
        is_turn_on = action == "turn_on"
        expected_state = "on" if is_turn_on else "off"

        # 1. Read Prior Physical State
        prior_state = "unknown"
        prior_error = None
        try:
            prior_data = ha_client.state(entity_id) if hasattr(ha_client, "state") else {}
            prior_state = str((prior_data or {}).get("state") or "unknown")
        except Exception as exc:
            prior_state = "unreachable_before"
            prior_error = type(exc).__name__

        # 2. Execute Physical Command
        ha_sent = False
        ha_error = None
        ha_command_at = _now_iso()
        try:
            res = ha_client.light(entity_id, on=is_turn_on, confirm=True)
            ha_sent = bool((res or {}).get("sent", False))
        except Exception as exc:
            ha_error = f"{type(exc).__name__}: {exc}"

        # 3. Read Post Physical State (never assume HTTP 200 == physical transition)
        if post_read_delay > 0:
            time.sleep(post_read_delay)
        post_state = "unknown"
        post_error = None
        try:
            post_data = ha_client.state(entity_id) if hasattr(ha_client, "state") else {}
            post_state = str((post_data or {}).get("state") or "unknown")
        except Exception as exc:
            post_state = "unreachable_after"
            post_error = type(exc).__name__

        # 4. Physical Verification
        physical_match = bool(ha_sent and post_state == expected_state)
        if ha_error or not ha_sent:
            final_status = "EXECUTION_FAILED"
            outcome = "EXECUTION_ERROR"
        elif physical_match:
            final_status = "APPROVED_AND_EXECUTED"
            outcome = "VERIFIED_PHYSICAL_TRANSITION"
        else:
            final_status = "EXECUTION_UNVERIFIED"
            outcome = "COMMAND_SENT_POST_STATE_MISMATCH"

        completed_at = _now_iso()
        receipt_payload: Dict[str, Any] = {
            "receipt_id": f"rcpt_{request_id}",
            "request_id": request_id,
            "correlation_id": req["correlation_id"],
            "nonce": req["nonce"],
            "entity_id": entity_id,
            "action": action,
            "requestor": req["requestor"],
            "approver": approver,
            "approved_at": now_iso,
            "command_sent_at": ha_command_at,
            "completed_at": completed_at,
            "prior_state": prior_state,
            "post_state": post_state,
            "expected_state": expected_state,
            "ha_command_sent": ha_sent,
            "physical_match": physical_match,
            "outcome": outcome,
            "status": final_status,
            "prior_error": prior_error,
            "ha_error": ha_error,
            "post_error": post_error,
            "source": "HOME_ASSISTANT_AUTHENTIC",
        }
        receipt_hash = compute_receipt_hash(receipt_payload)
        receipt_payload["receipt_hash"] = receipt_hash
        canonical_json = json.dumps(receipt_payload, sort_keys=True, separators=(",", ":"))

        with self._lock, self._conn() as conn:
            conn.execute(
                """
                UPDATE action_requests
                SET status = ?, prior_state = ?, post_state = ?,
                    physical_match = ?, receipt_hash = ?, receipt_json = ?
                WHERE request_id = ?
                """,
                (
                    final_status,
                    prior_state,
                    post_state,
                    1 if physical_match else 0,
                    receipt_hash,
                    canonical_json,
                    request_id,
                ),
            )
            conn.commit()

        return receipt_payload

    def reject_request(self, request_id: str, approver: str, reason: str = "") -> Dict[str, Any]:
        """Atomically rejects a pending request and records a verifiable SHA-256 rejection receipt."""
        now_iso = _now_iso()
        with self._lock, self._conn() as conn:
            self._expire_stale_pending(conn, now_iso)
            cur = conn.execute(
                """
                UPDATE action_requests
                SET status = 'REJECTED_BY_OWNER', resolved_at = ?, approver = ?
                WHERE request_id = ? AND status = 'PENDING_APPROVAL' AND expires_at >= ?
                """,
                (now_iso, approver, request_id, now_iso),
            )
            conn.commit()
            if cur.rowcount == 0:
                row = conn.execute("SELECT * FROM action_requests WHERE request_id = ?", (request_id,)).fetchone()
                if not row:
                    raise KeyError(f"Action request {request_id!r} not found")
                raise ConflictError(f"Cannot reject request {request_id!r} with status {row['status']!r}")

            req = dict(conn.execute("SELECT * FROM action_requests WHERE request_id = ?", (request_id,)).fetchone())

        receipt_payload: Dict[str, Any] = {
            "receipt_id": f"rcpt_rej_{request_id}",
            "request_id": request_id,
            "correlation_id": req["correlation_id"],
            "nonce": req["nonce"],
            "entity_id": req["entity_id"],
            "action": req["action"],
            "requestor": req["requestor"],
            "approver": approver,
            "rejected_at": now_iso,
            "reason": (reason or "").strip() or "Rejected by authorized owner",
            "status": "REJECTED_BY_OWNER",
        }
        receipt_hash = compute_receipt_hash(receipt_payload)
        receipt_payload["receipt_hash"] = receipt_hash
        canonical_json = json.dumps(receipt_payload, sort_keys=True, separators=(",", ":"))

        with self._lock, self._conn() as conn:
            conn.execute(
                "UPDATE action_requests SET receipt_hash = ?, receipt_json = ? WHERE request_id = ?",
                (receipt_hash, canonical_json, request_id),
            )
            conn.commit()

        return receipt_payload
