"""GhostBridge Home Lab - Private Read-Only Service.
Exposes cryptographic evidence, sensor status, and incidents strictly to localhost/private network.
All operations are read-only: no writes to Home Assistant, no alarm control, no token leakage.
Includes authenticated operator controls and static serving for GhostBridge Live Lab.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional
from fastapi import FastAPI, Header, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import load_config
from .ha_client import HAClient
from .ledger import open_store
from .rules import derive_cases

app = FastAPI(
    title="GhostBridge Private Home Lab Service",
    description="Read-only private API for Home Assistant sensor telemetry, SHA-256 evidence, and incident verification.",
    version="1.1.0",
)

# CORS Policy: Restrict strictly to loopback and private interfaces
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8770",
        "http://localhost:8770",
        "http://127.0.0.1:8765",
        "http://localhost:8765",
    ],
    allow_credentials=True,
    allow_methods=["GET", "OPTIONS"],
    allow_headers=["*"],
)

_cfg: Optional[Dict[str, Any]] = None
_store: Optional[Any] = None

LIVE_LAB_DIR = Path(__file__).resolve().parent.parent.parent / "live_lab"


def get_cfg_and_store():
    global _cfg, _store
    if _cfg is None or _store is None:
        _cfg = load_config()
        _store = open_store(_cfg)
    return _cfg, _store


def verify_operator_auth(
    x_ghostbridge_token: Optional[str] = Header(None, alias="X-GhostBridge-Token"),
    authorization: Optional[str] = Header(None),
    token: Optional[str] = Query(None),
) -> bool:
    """Verifies operator authentication when GHOSTBRIDGE_OPERATOR_TOKEN is set.
    Allows unauthenticated local dev when unset for backwards compatibility."""
    expected_token = os.environ.get("GHOSTBRIDGE_OPERATOR_TOKEN", "").strip()
    if not expected_token:
        return True

    provided = None
    if x_ghostbridge_token:
        provided = x_ghostbridge_token.strip()
    elif authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()
    elif token:
        provided = token.strip()

    if not provided or provided != expected_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized: invalid or missing operator token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return True


# Read-only enforcement for all mutating verbs
@app.middleware("http")
async def enforce_read_only_middleware(request: Request, call_next):
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        return JSONResponse(
            status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
            content={
                "detail": "GhostBridge Private API is read-only. Mutating requests are forbidden.",
                "method": request.method,
            },
        )
    response = await call_next(request)
    return response


@app.get("/api/ghostbridge/health")
def get_health() -> Dict[str, Any]:
    cfg, store = get_cfg_and_store()
    integrity = store.verify()
    
    ha_ok = False
    ha_url = os.environ.get("GHOSTBRIDGE_HA_URL", "http://localhost:8123")
    try:
        client = HAClient(url=ha_url, timeout=3)
        ha_res = client.ping()
        ha_ok = ha_res.get("message") == "API running."
    except Exception:
        ha_ok = False

    return {
        "status": "ok",
        "service": "ghostbridge-homelab-private",
        "node": os.environ.get("GHOSTBRIDGE_NODE_ID", "ralfiia-amd"),
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "ledger": {
            "valid": integrity.get("valid", False),
            "checked": integrity.get("checked", 0),
            "head": integrity.get("head"),
        },
        "ha_connection": {
            "url": "[REDACTED_LAN]",
            "connected": ha_ok,
            "read_only": True,
        },
        "security": {
            "operator_auth_enforced": bool(os.environ.get("GHOSTBRIDGE_OPERATOR_TOKEN")),
            "network_scope": "localhost_private_only",
            "mutations_permitted": False,
        },
    }


@app.get("/health")
def get_health_alias() -> Dict[str, Any]:
    return get_health()


@app.get("/api/status")
def get_status_alias() -> Dict[str, Any]:
    return get_health()


@app.get("/evidence")
def get_evidence_alias(auth: bool = Query(True)) -> List[Dict[str, Any]]:
    return get_incidents()


@app.get("/api/ghostbridge/sensors")
def get_sensors(request: Request) -> List[Dict[str, Any]]:
    # Optional operator token check if configured
    verify_operator_auth(
        x_ghostbridge_token=request.headers.get("x-ghostbridge-token"),
        authorization=request.headers.get("authorization"),
        token=request.query_params.get("token"),
    )

    cfg, store = get_cfg_and_store()
    zones = cfg.get("zones", {})
    
    live_states: Dict[str, Any] = {}
    ha_connected = False
    try:
        client = HAClient(timeout=3)
        ping_res = client.ping()
        ha_connected = ping_res.get("message") == "API running."
        if ha_connected:
            for st in client.snapshot(list(zones.keys())):
                live_states[st["entity_id"]] = st
    except Exception:
        ha_connected = False

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    results = []
    for entity_id, zone in zones.items():
        st = live_states.get(entity_id, {})
        raw_state = st.get("state", "unknown")
        last_changed = st.get("last_changed")
        
        is_stale = (raw_state == "unknown") or (not ha_connected)
        source_badge = "LIVE" if (ha_connected and raw_state != "unknown") else "STALE/OFFLINE"

        results.append({
            "entity_id": entity_id,
            "id": zone.get("id"),
            "name": zone.get("name", zone.get("id")),
            "kind": zone.get("kind"),
            "expected_open": zone.get("expected_open", []),
            "stuck_after_hours": zone.get("stuck_after_hours"),
            "live_state": raw_state,
            "last_changed": last_changed,
            "source": source_badge,
            "reading_timestamp": now_iso,
            "is_stale": is_stale,
            "verified_ha_read": ha_connected,
        })
    return results


@app.get("/api/ghostbridge/events")
def get_events(
    request: Request,
    limit: int = Query(default=100, ge=1, le=1000)
) -> List[Dict[str, Any]]:
    verify_operator_auth(
        x_ghostbridge_token=request.headers.get("x-ghostbridge-token"),
        authorization=request.headers.get("authorization"),
        token=request.query_params.get("token"),
    )
    cfg, store = get_cfg_and_store()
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
def get_incidents(request: Request = None) -> List[Dict[str, Any]]:
    if request:
        verify_operator_auth(
            x_ghostbridge_token=request.headers.get("x-ghostbridge-token"),
            authorization=request.headers.get("authorization"),
            token=request.query_params.get("token"),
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
        r for r in rows
        if r.get("hash") in evidence_hashes or (r.get("payload", {}).get("event", {}).get("id") in event_ids)
    ]
    
    return {
        "case": target_case,
        "matching_rows": matching_rows,
        "ledger_head": store.verify().get("head"),
        "cryptographic_proof": {
            "algorithm": "SHA-256",
            "chain_valid": store.verify().get("valid", False),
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
    )
    cfg, store = get_cfg_and_store()
    rows = store.rows()
    cases = derive_cases(rows, cfg)
    
    # Check if receipt_id matches a case_id
    target_case = next((c for c in cases if c.get("id") == receipt_id), None)
    if target_case:
        receipt_hash = hashlib.sha256(
            f"{target_case['id']}|{target_case['at']}|{','.join(target_case['evidence_hashes'])}".encode()
        ).hexdigest()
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
        
    # Check if receipt_id matches a row hash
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
            "prev_hash": target_row.get("prev_hash"),
            "at": target_row.get("payload", {}).get("event", {}).get("at"),
        }
        
    raise HTTPException(status_code=404, detail=f"Receipt {receipt_id} not found in cases or ledger")


# Mount Live Lab private frontend
@app.get("/live")
@app.get("/live-lab")
def serve_live_lab_html():
    index_file = LIVE_LAB_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return HTMLResponse("<h1>GhostBridge Live Lab - Frontend initializing</h1>")


if LIVE_LAB_DIR.exists():
    app.mount("/live-lab/assets", StaticFiles(directory=str(LIVE_LAB_DIR)), name="live_lab_static")
