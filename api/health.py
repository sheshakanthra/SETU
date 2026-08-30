import logging
import os
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from fastapi import APIRouter
from sqlalchemy import text as sqltext

from db import engine
from edge.worker import worker_status

logger = logging.getLogger("setu.health")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
logger.setLevel(logging.INFO)

router = APIRouter()

PROBE_TIMEOUT_SEC = 2.0
POLL_INTERVAL_SEC = float(os.environ.get("HEALTH_POLL_INTERVAL_SEC", "30"))


def _tcp_probe(rtsp_url: str, timeout: float = PROBE_TIMEOUT_SEC) -> bool:
    """Fast TCP-connect probe — proves the port is reachable, not that the
    stream opens cleanly (that's the edge worker's job)."""
    parsed = urlparse(rtsp_url)
    if not parsed.hostname:
        return False
    try:
        with socket.create_connection((parsed.hostname, parsed.port or 554), timeout=timeout):
            return True
    except OSError:
        return False


def poll_all_cameras() -> dict:
    with engine.connect() as conn:
        rows = conn.execute(sqltext("SELECT id, rtsp_url FROM camera")).fetchall()

    def probe_one(row):
        return row.id, _tcp_probe(row.rtsp_url) if row.rtsp_url else False

    results: dict[int, bool] = {}
    with ThreadPoolExecutor(max_workers=10) as pool:
        for cam_id, reachable in pool.map(probe_one, rows):
            results[cam_id] = reachable

    with engine.begin() as conn:
        for cam_id, reachable in results.items():
            conn.execute(
                sqltext("UPDATE camera SET reachable = :reachable, last_seen_at = now() WHERE id = :id"),
                {"reachable": reachable, "id": cam_id},
            )

    reachable_count = sum(1 for v in results.values() if v)
    logger.info("health poll: %d/%d cameras reachable", reachable_count, len(results))
    return {"checked": len(results), "reachable": reachable_count}


class HealthPoller:
    def __init__(self):
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="health-poller", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                poll_all_cameras()
            except Exception:
                logger.exception("health poll failed")
            if self._stop_event.wait(timeout=POLL_INTERVAL_SEC):
                break


poller = HealthPoller()


@router.get("/health/cameras")
def health_cameras():
    with engine.connect() as conn:
        rows = conn.execute(
            sqltext("SELECT id, name, reachable, last_seen_at FROM camera ORDER BY id")
        ).fetchall()

    live = {w["camera_id"]: w for w in worker_status()}

    result = []
    for r in rows:
        worker = live.get(r.id)
        result.append(
            {
                "camera_id": r.id,
                "camera_name": r.name,
                "reachable": r.reachable,
                "last_checked_at": r.last_seen_at.isoformat() if r.last_seen_at else None,
                "worker": (
                    {
                        "running": worker["running"],
                        "transport": worker["transport"],
                        "frames_processed": worker["frames_processed"],
                        "events_emitted": worker["events_emitted"],
                        "uptime_sec": worker["uptime_sec"],
                    }
                    if worker
                    else None
                ),
            }
        )
    return result
