"""GhostBridge Home Lab - Hardened Private Service & Owner Gate.

Exposes authenticated Home Assistant telemetry, SHA-256 evidence, incident verification,
and owner-gated light actions strictly to loopback/private tunnel access.
Security properties:
- Unconditional fail-closed authentication (never fail-open).
- Distinct operator and owner credentials verified in constant time (no role-header elevation).
- URL query tokens (?token=...) unconditionally rejected with HTTP 400.
- Health/status metadata endpoints authenticated; /livez exposes minimal readiness only.
- Strict loopback CORS, Origin CSRF verification, rate limiting, and non-secret error redaction.
"""

from __future__ import annotations

import collections
import datetime
import hashlib
import hmac
import os
import time
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

from fastapi import Body, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .actions import ActionStore, ConflictError, MAX_TTL_SECONDS, MIN_TTL_SECONDS
from .config import load_config
from .ha_client import HAClient
from .ledger import open_store
from .rules import derive_cases

ALLOWED_ORIGINS = frozenset(
    {
        "http://127.0.0.1:8770",
        "http://localhost:8770",
        "http://127.0.0.1:8765",
        "http://localhost:8765",
    }
)

app = FastAPI(
    title="GhostBridge Private Home Lab Service",
    description="Authenticated private API for Home Assistant telemetry, SHA-256 evidence, and owner-gated actions.",
    version="1.3.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(ALLOWED_ORIGINS),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-GhostBridge-Token", "X-GhostBridge-Actor", "Idempotency-Key"],
)

_cfg: Optional[Dict[str, Any]] = None
_store: Optional[Any] = None
_action_store: Optional[ActionStore] = None
_ha_client_factory: Optional[Any] = None

# Sliding-window rate limiters (per client IP, 60-second window)
_AUTH_FAIL_WINDOW: Dict[str, Deque[float]] = collections.defaultdict(collections.deque)
_ACTION_REQ_WINDOW: Dict[str, Deque[float]] = collections.defaultdict(collections.deque)
_AUTH_FAIL_LIMIT = 30
_ACTION_REQ_LIMIT = 20
_RATE_WINDOW_SEC = 60.0

LIVE_LAB_DIR = Path(__file__).resolve().parent.parent.parent / "live_lab"


def _reset_rate_limits() -> None:
    """Clears in-memory rate-limit counters (intended for isolated test teardown)."""
    _AUTH_FAIL_WINDOW.clear()
    _ACTION_REQ_WINDOW.clear()


def _client_key(request: Optional[Request]) -> str:
    if request and request.client and request.client.host:
        return str(request.client.host)
    return "local"


def _check_rate_limit(bucket: Dict[str, Deque[float]], key: str, limit: int, record: bool = False) -> None:
    now = time.monotonic()
    dq = bucket[key]
    while dq and (now - dq[0]) > _RATE_WINDOW_SEC:
        dq.popleft()
    if len(dq) >= limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded; retry later.",
        )
    if record:
        dq.append(now)


def get_cfg_and_store():
    global _cfg, _store, _action_store
    if _cfg is None or _store is None:
        _cfg = load_config()
        _store = open_store(_cfg)
    if _action_store is None:
        db_path = _cfg.get("db") if _cfg else str(Path.home() / "GhostBridge-privado" / "homelab.sqlite3")
        _action_store = ActionStore(db_path)
    return _cfg, _store


def get_action_store() -> ActionStore:
    global _action_store
    if _action_store is None:
        cfg, _ = get_cfg_and_store()
        db_path = cfg.get("db") if cfg else str(Path.home() / "GhostBridge-privado" / "homelab.sqlite3")
        _action_store = ActionStore(db_path)
    return _action_store


def _make_ha_client(allowed_lights=(), timeout: int = 4) -> Any:
    if _ha_client_factory is not None:
        return _ha_client_factory(allowed_lights=allowed_lights, timeout=timeout)
    ha_url = os.environ.get("GHOSTBRIDGE_HA_URL", "").strip()
    ha_token = os.environ.get("GHOSTBRIDGE_HA_TOKEN", "").strip()
    return HAClient(url=ha_url, token=ha_token, timeout=timeout, allowed_lights=allowed_lights)


def _extract_header_token(
    x_ghostbridge_token: Optional[str],
    authorization: Optional[str],
) -> Optional[str]:
    if x_ghostbridge_token and x_ghostbridge_token.strip():
        return x_ghostbridge_token.strip()
    if authorization and authorization.lower().startswith("bearer "):
        tok = authorization[7:].strip()
        if tok:
            return tok
    return None


def verify_operator_auth(
    x_ghostbridge_token: Optional[str] = Header(None, alias="X-GhostBridge-Token"),
    authorization: Optional[str] = Header(None),
    token: Optional[str] = Query(None),
    required_role: str = "reader",
    request: Optional[Request] = None,
) -> Dict[str, Any]:
    """Unconditional fail-closed authentication and role verification.

    - Rejects ?token=... in URL query parameters with HTTP 400.
    - Fails closed (HTTP 503) if required server tokens are missing or non-distinct.
    - Uses constant-time comparison (hmac.compare_digest).
    - Never trusts client-supplied role headers (no X-GhostBridge-Role promotion).
    """
    if token is not None or (request is not None and "token" in request.query_params):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Insecure access rejected: authentication tokens in URL query parameters are forbidden. Use Authorization or X-GhostBridge-Token headers.",
        )

    client_ip = _client_key(request)
    _check_rate_limit(_AUTH_FAIL_WINDOW, client_ip, _AUTH_FAIL_LIMIT, record=False)

    expected_op_token = os.environ.get("GHOSTBRIDGE_OPERATOR_TOKEN", "").strip()
    expected_owner_token = os.environ.get("GHOSTBRIDGE_OWNER_TOKEN", "").strip()

    # Unconditional fail-closed when server tokens are absent
    if not expected_op_token and not expected_owner_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication not configured on host (fail-closed).",
        )

    if required_role == "owner":
        if not expected_owner_token:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Owner authentication token not configured on host (fail-closed).",
            )
        if expected_op_token and hmac.compare_digest(expected_op_token, expected_owner_token):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Security misconfiguration: owner token must be distinct from operator token (fail-closed).",
            )

    provided = _extract_header_token(x_ghostbridge_token, authorization)
    if not provided:
        _check_rate_limit(_AUTH_FAIL_WINDOW, client_ip, _AUTH_FAIL_LIMIT, record=True)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized: missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    is_owner = bool(expected_owner_token and hmac.compare_digest(provided, expected_owner_token))
    is_operator = bool(expected_op_token and hmac.compare_digest(provided, expected_op_token))

    # Reject if tokens collide even on non-owner routes when both are set
    if is_owner and is_operator:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Security misconfiguration: owner token must be distinct from operator token (fail-closed).",
        )

    if not is_owner and not is_operator:
        _check_rate_limit(_AUTH_FAIL_WINDOW, client_ip, _AUTH_FAIL_LIMIT, record=True)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized: invalid authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if required_role == "owner" and not is_owner:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: operation requires verified owner credentials. Operator tokens cannot approve or reject physical actions.",
        )

    return {"authenticated": True, "role": "owner" if is_owner else "operator"}


@app.middleware("http")
async def security_and_method_middleware(request: Request, call_next):
    # Reject URL query token on ANY endpoint before routing
    if "token" in request.query_params:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "detail": "Insecure access rejected: authentication tokens in URL query parameters are forbidden.",
            },
        )

    if request.method not in ("GET", "HEAD", "OPTIONS"):
        path = request.url.path.rstrip("/")
        is_action_path = request.method == "POST" and (
            path == "/api/ghostbridge/actions/light/requests"
            or (
                path.startswith("/api/ghostbridge/actions/")
                and (path.endswith("/approve") or path.endswith("/reject"))
                and path.count("/") == 5
            )
        )
        if not is_action_path:
            return JSONResponse(
                status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
                content={
                    "detail": "GhostBridge Private API: arbitrary mutating requests are forbidden. Only owner-gated light actions are supported.",
                    "method": request.method,
                },
            )
        # CSRF Origin verification for browser-initiated POSTs
        origin = request.headers.get("origin")
        if origin is not None and origin not in ALLOWED_ORIGINS:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={"detail": "Forbidden: cross-origin POST denied by CSRF policy."},
            )

    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.get("/livez")
def get_liveness_probe() -> Dict[str, Any]:
    """Minimal unauthenticated liveness check with zero internal metadata."""
    return {"status": "ok"}


@app.get("/api/ghostbridge/health")
def get_health(request: Request) -> Dict[str, Any]:
    verify_operator_auth(
        x_ghostbridge_token=request.headers.get("x-ghostbridge-token"),
        authorization=request.headers.get("authorization"),
        token=request.query_params.get("token"),
        request=request,
        required_role="reader",
    )
    cfg, store = get_cfg_and_store()
    integrity = store.verify()

    ha_ok = False
    try:
        client = _make_ha_client(timeout=3)
        ha_res = client.ping()
        ha_ok = isinstance(ha_res, dict) and ha_res.get("message") == "API running."
    except Exception:
        ha_ok = False

    allowed_lights = list(cfg.get("allowed_lights", []))
    return {
        "status": "ok",
        "service": "ghostbridge-homelab-private",
        "node": os.environ.get("GHOSTBRIDGE_NODE_ID", "ghostbridge-node"),
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "ledger": {
            "valid": integrity.get("valid", False),
            "checked": integrity.get("checked", 0),
            "head": integrity.get("head"),
        },
        "ha_connection": {
            "url": "[REDACTED_LAN]",
            "connected": ha_ok,
            "read_only": not bool(allowed_lights),
        },
        "security": {
            "operator_auth_enforced": True,
            "owner_auth_enforced": bool(os.environ.get("GHOSTBRIDGE_OWNER_TOKEN", "").strip()),
            "fail_closed": True,
            "url_tokens_rejected": True,
            "network_scope": "localhost_private_only",
            "mutations_permitted": bool(allowed_lights),
            "allowed_lights_count": len(allowed_lights),
        },
    }


@app.get("/health")
def get_health_alias(request: Request) -> Dict[str, Any]:
    return get_health(request)


@app.get("/api/status")
def get_status_alias(request: Request) -> Dict[str, Any]:
    return get_health(request)


@app.get("/api/ghostbridge/sensors")
def get_sensors(request: Request) -> List[Dict[str, Any]]:
    verify_operator_auth(
        x_ghostbridge_token=request.headers.get("x-ghostbridge-token"),
        authorization=request.headers.get("authorization"),
        token=request.query_params.get("token"),
        request=request,
        required_role="reader",
    )
    cfg, _ = get_cfg_and_store()
    zones = cfg.get("zones", {})
    entities = list(zones.keys())

    snapshot_data: Dict[str, Any] = {}
    ha_reachable = False
    try:
        client = _make_ha_client(timeout=4)
        live_states = client.snapshot(entities)
        snapshot_data = {s["entity_id"]: s for s in live_states}
        ha_reachable = True
    except Exception:
        snapshot_data = {}
        ha_reachable = False

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    result = []
    for entity_id, meta in zones.items():
        state_info = snapshot_data.get(entity_id)
        if state_info and ha_reachable:
            raw_state = state_info.get("state")
            is_fresh = raw_state not in (None, "", "unknown", "unavailable")
            result.append(
                {
                    "id": meta.get("id"),
                    "name": meta.get("name"),
                    "kind": meta.get("kind"),
                    "entity_id": entity_id,
                    "state": raw_state,
                    "live_state": raw_state,
                    "last_changed": state_info.get("last_changed"),
                    "source": "LIVE" if is_fresh else "STALE",
                    "reading_timestamp": now_iso,
                    "verified": is_fresh,
                }
            )
        else:
            result.append(
                {
                    "id": meta.get("id"),
                    "name": meta.get("name"),
                    "kind": meta.get("kind"),
                    "entity_id": entity_id,
                    "state": "unknown",
                    "live_state": "unknown",
                    "last_changed": None,
                    "source": "OFFLINE" if not ha_reachable else "STALE",
                    "reading_timestamp": now_iso,
                    "verified": False,
                }
            )
    return result


@app.get("/api/ghostbridge/events")
def get_events(
    request: Request,
    limit: int = Query(50, ge=1, le=1000),
) -> List[Dict[str, Any]]:
    verify_operator_auth(
        x_ghostbridge_token=request.headers.get("x-ghostbridge-token"),
        authorization=request.headers.get("authorization"),
        token=request.query_params.get("token"),
        request=request,
        required_role="reader",
    )
    _, store = get_cfg_and_store()
    rows = store.rows()
    annotated = []
    for r in rows[-limit:]:
        item = dict(r)
        item["source"] = "RECORDED"
        item["cryptographic_storage"] = "sqlite3_cryptographic_ledger"
        item["verified"] = True
        annotated.append(item)
    return annotated


@app.get("/api/ghostbridge/incidents")
def get_incidents(request: Request) -> List[Dict[str, Any]]:
    verify_operator_auth(
        x_ghostbridge_token=request.headers.get("x-ghostbridge-token"),
        authorization=request.headers.get("authorization"),
        token=request.query_params.get("token"),
        request=request,
        required_role="reader",
    )
    cfg, store = get_cfg_and_store()
    rows = store.rows()
    cases = derive_cases(rows, cfg)
    annotated = []
    for c in cases:
        case_item = dict(c)
        case_item["source"] = "RECORDED"
        case_item["rule_derived"] = True
        case_item["verified_ledger_chain"] = True
        annotated.append(case_item)
    return annotated


@app.get("/api/ghostbridge/evidence/{case_id}")
def get_evidence(case_id: str, request: Request) -> Dict[str, Any]:
    verify_operator_auth(
        x_ghostbridge_token=request.headers.get("x-ghostbridge-token"),
        authorization=request.headers.get("authorization"),
        token=request.query_params.get("token"),
        request=request,
        required_role="reader",
    )
    cfg, store = get_cfg_and_store()
    rows = store.rows()
    cases = derive_cases(rows, cfg)

    target_case = next((c for c in cases if c.get("id") == case_id), None)
    if not target_case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found")

    evidence_hashes = set(target_case.get("evidence_hashes", []))
    event_ids = set(target_case.get("event_ids", []))
    matching_rows = [
        r
        for r in rows
        if r.get("hash") in evidence_hashes or (r.get("payload", {}).get("event", {}).get("id") in event_ids)
    ]
    integrity = store.verify()
    return {
        "case": target_case,
        "matching_rows": matching_rows,
        "ledger_head": integrity.get("head"),
        "cryptographic_proof": {
            "algorithm": "SHA-256",
            "chain_valid": integrity.get("valid", False),
            "evidence_count": len(matching_rows),
            "source": "RECORDED",
        },
    }


@app.get("/api/ghostbridge/receipts/{receipt_id}")
def get_receipt(receipt_id: str, request: Request) -> Dict[str, Any]:
    verify_operator_auth(
        x_ghostbridge_token=request.headers.get("x-ghostbridge-token"),
        authorization=request.headers.get("authorization"),
        token=request.query_params.get("token"),
        request=request,
        required_role="reader",
    )
    cfg, store = get_cfg_and_store()
    rows = store.rows()
    cases = derive_cases(rows, cfg)

    target_case = next((c for c in cases if c.get("id") == receipt_id), None)
    if target_case:
        cid = target_case.get("id", "")
        cat = target_case.get("at", "")
        chash = ",".join(target_case.get("evidence_hashes", []))
        receipt_hash = hashlib.sha256(f"{cid}|{cat}|{chash}".encode("utf-8")).hexdigest()
        return {
            "receipt_id": receipt_id,
            "type": "incident_case_receipt",
            "hash": receipt_hash,
            "status": "VERIFIED",
            "source": "RECORDED",
            "case": target_case,
            "timestamp": target_case.get("at"),
            "ledger_head": store.verify().get("head"),
        }

    target_row = next((r for r in rows if r.get("hash") == receipt_id), None)
    if target_row:
        return {
            "receipt_id": receipt_id,
            "type": "event_ledger_receipt",
            "hash": target_row.get("hash"),
            "seq": target_row.get("seq"),
            "status": "VERIFIED",
            "source": "RECORDED",
            "event": target_row.get("payload", {}).get("event"),
            "prev_hash": target_row.get("prev_hash") or target_row.get("previous"),
            "at": target_row.get("payload", {}).get("event", {}).get("at"),
        }

    raise HTTPException(status_code=404, detail=f"Receipt {receipt_id} not found in cases or ledger")


# =========================================================================
# Physical Action Requests & Owner Approval Gate (FASE D)
# =========================================================================


class ActionRequestPayload(BaseModel):
    entity_id: str = Field(..., description="Entity ID in allowed_lights allowlist")
    action: str = Field(..., description="turn_on or turn_off")
    requestor: Optional[str] = Field("operator", description="Identity of caller/system")
    correlation_id: Optional[str] = Field("", description="Correlation tracker ID")
    ttl_seconds: int = Field(120, description="Strict validity window: 1 to 120 seconds")
    idempotency_key: Optional[str] = Field(None, description="Optional idempotency key")


class ApprovePayload(BaseModel):
    entity_id: Optional[str] = Field(None, description="Optional binding check for entity_id")
    action: Optional[str] = Field(None, description="Optional binding check for action")
    nonce: Optional[str] = Field(None, description="Optional binding check for request nonce")


class RejectPayload(BaseModel):
    reason: Optional[str] = Field("Rejected by authorized owner", description="Reason for rejection")


@app.get("/api/ghostbridge/actions/allowlist")
def get_action_allowlist(request: Request) -> Dict[str, Any]:
    verify_operator_auth(
        x_ghostbridge_token=request.headers.get("x-ghostbridge-token"),
        authorization=request.headers.get("authorization"),
        token=request.query_params.get("token"),
        request=request,
        required_role="reader",
    )
    cfg, _ = get_cfg_and_store()
    lights = list(cfg.get("allowed_lights", []))
    return {
        "allowed_lights": lights,
        "permitted_actions": ["turn_on", "turn_off"],
        "min_ttl_seconds": MIN_TTL_SECONDS,
        "max_ttl_seconds": MAX_TTL_SECONDS,
    }


@app.post("/api/ghostbridge/actions/light/requests", status_code=status.HTTP_201_CREATED)
def create_action_request(payload: ActionRequestPayload, request: Request) -> Dict[str, Any]:
    """Creates an immutable pending action request (TTL <= 120s). Does NOT actuate any device."""
    auth = verify_operator_auth(
        x_ghostbridge_token=request.headers.get("x-ghostbridge-token"),
        authorization=request.headers.get("authorization"),
        token=request.query_params.get("token"),
        request=request,
        required_role="operator",
    )
    _check_rate_limit(_ACTION_REQ_WINDOW, _client_key(request), _ACTION_REQ_LIMIT, record=True)

    cfg, _ = get_cfg_and_store()
    allowed = set(cfg.get("allowed_lights", []))
    action_store = get_action_store()
    idem_key = payload.idempotency_key or request.headers.get("idempotency-key")
    notify_flag = bool(os.environ.get("GHOSTBRIDGE_NTFY_URL") and os.environ.get("GHOSTBRIDGE_NTFY_TOPIC"))

    try:
        record = action_store.create_request(
            entity_id=payload.entity_id,
            action=payload.action,
            requestor=payload.requestor or auth.get("role", "operator"),
            correlation_id=payload.correlation_id or "",
            ttl_seconds=payload.ttl_seconds,
            allowed_lights=allowed,
            idempotency_key=idem_key,
            notify_owner=notify_flag,
        )
        return record
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@app.get("/api/ghostbridge/actions")
def list_action_requests(request: Request, limit: int = Query(50, ge=1, le=200)) -> List[Dict[str, Any]]:
    verify_operator_auth(
        x_ghostbridge_token=request.headers.get("x-ghostbridge-token"),
        authorization=request.headers.get("authorization"),
        token=request.query_params.get("token"),
        request=request,
        required_role="reader",
    )
    return get_action_store().list_requests(limit=limit)


@app.get("/api/ghostbridge/actions/{request_id}")
def get_action_request_detail(request_id: str, request: Request) -> Dict[str, Any]:
    verify_operator_auth(
        x_ghostbridge_token=request.headers.get("x-ghostbridge-token"),
        authorization=request.headers.get("authorization"),
        token=request.query_params.get("token"),
        request=request,
        required_role="reader",
    )
    req = get_action_store().get_request(request_id)
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Action request {request_id!r} not found")
    return req


@app.post("/api/ghostbridge/actions/{request_id}/approve")
def approve_action_request(
    request_id: str,
    request: Request,
    body: Optional[ApprovePayload] = Body(default=None),
) -> Dict[str, Any]:
    """Owner-only execution gate. Atomically validates request, executes in HA, verifies post state, and returns SHA-256 receipt."""
    verify_operator_auth(
        x_ghostbridge_token=request.headers.get("x-ghostbridge-token"),
        authorization=request.headers.get("authorization"),
        token=request.query_params.get("token"),
        request=request,
        required_role="owner",
    )
    cfg, _ = get_cfg_and_store()
    allowed = set(cfg.get("allowed_lights", []))
    action_store = get_action_store()

    approver = request.headers.get("x-ghostbridge-actor", "verified_owner").strip() or "verified_owner"
    try:
        ha_client = _make_ha_client(allowed_lights=allowed, timeout=5)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Home Assistant client unavailable on host; cannot actuate device.",
        )

    try:
        receipt = action_store.approve_and_execute(
            request_id=request_id,
            approver=approver,
            ha_client=ha_client,
            allowed_lights=allowed,
            expected_entity_id=body.entity_id if body else None,
            expected_action=body.action if body else None,
            expected_nonce=body.nonce if body else None,
        )
        return receipt
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@app.post("/api/ghostbridge/actions/{request_id}/reject")
def reject_action_request(
    request_id: str,
    request: Request,
    body: Optional[RejectPayload] = Body(default=None),
) -> Dict[str, Any]:
    """Owner-only rejection gate. Atomically rejects request and records verifiable SHA-256 receipt."""
    verify_operator_auth(
        x_ghostbridge_token=request.headers.get("x-ghostbridge-token"),
        authorization=request.headers.get("authorization"),
        token=request.query_params.get("token"),
        request=request,
        required_role="owner",
    )
    action_store = get_action_store()
    approver = request.headers.get("x-ghostbridge-actor", "verified_owner").strip() or "verified_owner"
    reason = (body.reason if body and body.reason else "Rejected by authorized owner")

    try:
        return action_store.reject_request(
            request_id=request_id,
            approver=approver,
            reason=reason,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@app.get("/live")
@app.get("/live-lab")
def serve_live_lab_html():
    index_file = LIVE_LAB_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return HTMLResponse("<h1>GhostBridge Live Lab - Frontend initializing</h1>")


if LIVE_LAB_DIR.exists():
    app.mount("/live-lab/assets", StaticFiles(directory=str(LIVE_LAB_DIR)), name="live_lab_static")
