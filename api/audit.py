"""Hash-chained audit log (plan.md §5 item 5 / HLD audit requirement).

Each row's payload_hash covers that row's own (ts, action, detail) plus the
previous row's payload_hash. Tampering with any row's content changes its
payload_hash, which no longer matches what the next row recorded as
prev_hash — so verification (see audit_verify) can walk the chain and detect
tampering anywhere in the history, not just at the edited row.
"""

import hashlib
import json
from datetime import datetime, timezone

from fastapi import APIRouter
from sqlalchemy import text as sqltext

from db import engine

router = APIRouter()


def _compute_hash(ts_iso: str, action: str, detail: dict, prev_hash: str | None) -> str:
    payload = json.dumps(
        {"ts": ts_iso, "action": action, "detail": detail, "prev_hash": prev_hash},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def log_action(action: str, detail: dict | None = None) -> None:
    detail = detail or {}
    ts = datetime.now(timezone.utc)
    ts_iso = ts.isoformat()

    with engine.begin() as conn:
        prev = conn.execute(sqltext("SELECT payload_hash FROM audit_log ORDER BY seq DESC LIMIT 1")).fetchone()
        prev_hash = prev.payload_hash if prev else None
        payload_hash = _compute_hash(ts_iso, action, detail, prev_hash)

        conn.execute(
            sqltext(
                """
                INSERT INTO audit_log (ts, action, detail, prev_hash, payload_hash)
                VALUES (:ts, :action, CAST(:detail AS jsonb), :prev_hash, :payload_hash)
                """
            ),
            {
                "ts": ts,
                "action": action,
                "detail": json.dumps(detail, default=str),
                "prev_hash": prev_hash,
                "payload_hash": payload_hash,
            },
        )


@router.get("/audit")
def list_audit(limit: int = 100):
    with engine.connect() as conn:
        rows = conn.execute(
            sqltext("SELECT seq, ts, action, detail, prev_hash, payload_hash FROM audit_log ORDER BY seq DESC LIMIT :limit"),
            {"limit": limit},
        ).fetchall()
    return [dict(r._mapping) for r in rows]


@router.get("/audit/verify")
def audit_verify():
    with engine.connect() as conn:
        rows = conn.execute(
            sqltext("SELECT seq, ts, action, detail, prev_hash, payload_hash FROM audit_log ORDER BY seq ASC")
        ).fetchall()

    expected_prev: str | None = None
    for r in rows:
        if r.prev_hash != expected_prev:
            return {"valid": False, "checked": r.seq, "broken_at": r.seq}
        recomputed = _compute_hash(r.ts.isoformat(), r.action, r.detail or {}, r.prev_hash)
        if recomputed != r.payload_hash:
            return {"valid": False, "checked": r.seq, "broken_at": r.seq}
        expected_prev = r.payload_hash

    return {"valid": True, "checked": len(rows), "broken_at": None}
