import asyncio
import csv
import hashlib
import logging
import os

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import text as sqltext

from db import DATA_DIR, engine
from edge.fuzzy import best_match, normalize_plate

logger = logging.getLogger("setu.watchlist")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
logger.setLevel(logging.INFO)

WATCHLIST_CSV = os.environ.get("WATCHLIST_CSV", os.path.join(DATA_DIR, "watchlist.csv"))
FUZZY_THRESHOLD = float(os.environ.get("WATCHLIST_FUZZY_THRESHOLD", "0.75"))

router = APIRouter()


class BloomFilter:
    """Plain bit-array Bloom filter — a fast "definitely not exact" pre-screen
    before falling to the pricier fuzzy scan. Not a performance necessity at
    watchlist sizes this small, but it's the documented design."""

    def __init__(self, size: int = 2048, hash_count: int = 4):
        self.size = size
        self.hash_count = hash_count
        self.bits = bytearray(size // 8 + 1)

    def _positions(self, item: str):
        for i in range(self.hash_count):
            digest = hashlib.sha256(f"{i}:{item}".encode()).digest()
            yield int.from_bytes(digest[:8], "big") % self.size

    def add(self, item: str) -> None:
        for pos in self._positions(item):
            self.bits[pos // 8] |= 1 << (pos % 8)

    def might_contain(self, item: str) -> bool:
        return all(self.bits[pos // 8] & (1 << (pos % 8)) for pos in self._positions(item))


_bloom: BloomFilter | None = None
_watchlist_cache: dict[str, dict] = {}  # normalized registration_no -> row dict


def load_watchlist() -> dict:
    """Load data/watchlist.csv, upsert into watchlist_vehicle, and rebuild the
    in-memory bloom filter + fuzzy-match candidate cache."""
    global _bloom, _watchlist_cache

    with open(WATCHLIST_CSV, newline="") as f:
        rows = list(csv.DictReader(f))

    bloom = BloomFilter(size=max(2048, len(rows) * 32))
    cache: dict[str, dict] = {}

    with engine.begin() as conn:
        for row in rows:
            plate_norm = normalize_plate(row["registration_no"])
            conn.execute(
                sqltext(
                    """
                    INSERT INTO watchlist_vehicle (registration_no, make, model, colour, list_type, fir_no)
                    VALUES (:registration_no, :make, :model, :colour, :list_type, :fir_no)
                    ON CONFLICT (registration_no) DO UPDATE SET
                        make = EXCLUDED.make, model = EXCLUDED.model, colour = EXCLUDED.colour,
                        list_type = EXCLUDED.list_type, fir_no = EXCLUDED.fir_no
                    """
                ),
                row,
            )
            bloom.add(plate_norm)
            cache[plate_norm] = row

    _bloom = bloom
    _watchlist_cache = cache
    logger.info("watchlist loaded: %d entries", len(cache))
    return {"loaded": len(cache)}


def check_watchlist(plate_text: str) -> dict | None:
    """Bloom pre-screen for an exact hit; confusion-aware fuzzy match otherwise.
    Returns {"row": watchlist_row, "score": float} or None."""
    if _bloom is None or not plate_text:
        return None
    plate_norm = normalize_plate(plate_text)

    if _bloom.might_contain(plate_norm):
        row = _watchlist_cache.get(plate_norm)
        if row is not None:
            return {"row": row, "score": 1.0}
        # Bloom false positive — fall through to fuzzy below.

    match = best_match(plate_norm, list(_watchlist_cache.keys()), threshold=FUZZY_THRESHOLD)
    if match:
        matched_plate, score = match
        return {"row": _watchlist_cache[matched_plate], "score": score}
    return None


class AlertBroadcaster:
    """Fans out new alerts to connected /ws/alerts clients. Alerts originate on
    edge worker threads, not the asyncio loop, so broadcasting is scheduled
    thread-safely onto the loop captured at startup."""

    def __init__(self):
        self._connections: set[WebSocket] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._connections.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._connections.discard(ws)

    async def _broadcast(self, payload: dict) -> None:
        dead = []
        for ws in list(self._connections):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._connections.discard(ws)

    def broadcast_threadsafe(self, payload: dict) -> None:
        if self._loop is None:
            return
        asyncio.run_coroutine_threadsafe(self._broadcast(payload), self._loop)


broadcaster = AlertBroadcaster()


def check_and_alert(event_id: int, camera_id: int, plate_text: str) -> None:
    """Called from the edge worker after a vehicle_event write. Checks the
    plate against the watchlist and, on a match, writes + broadcasts an alert."""
    match = check_watchlist(plate_text)
    if match is None:
        return

    row, score = match["row"], match["score"]
    with engine.begin() as conn:
        result = conn.execute(
            sqltext(
                """
                INSERT INTO alert (event_id, camera_id, plate_text, matched_plate, list_type, fir_no, match_score)
                VALUES (:event_id, :camera_id, :plate_text, :matched_plate, :list_type, :fir_no, :match_score)
                RETURNING id, created_at
                """
            ),
            {
                "event_id": event_id,
                "camera_id": camera_id,
                "plate_text": plate_text,
                "matched_plate": row["registration_no"],
                "list_type": row.get("list_type"),
                "fir_no": row.get("fir_no"),
                "match_score": score,
            },
        ).fetchone()

    logger.info(
        "ALERT camera=%s plate=%s matched=%s list_type=%s score=%.2f fir=%s",
        camera_id, plate_text, row["registration_no"], row.get("list_type"), score, row.get("fir_no"),
    )

    broadcaster.broadcast_threadsafe(
        {
            "id": result.id,
            "event_id": event_id,
            "camera_id": camera_id,
            "plate_text": plate_text,
            "matched_plate": row["registration_no"],
            "list_type": row.get("list_type"),
            "fir_no": row.get("fir_no"),
            "match_score": score,
            "created_at": result.created_at.isoformat(),
        }
    )


@router.websocket("/ws/alerts")
async def ws_alerts(websocket: WebSocket):
    await broadcaster.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        broadcaster.disconnect(websocket)


@router.get("/alerts")
def list_alerts(limit: int = 100):
    with engine.connect() as conn:
        rows = conn.execute(
            sqltext("SELECT * FROM alert ORDER BY id DESC LIMIT :limit"), {"limit": limit}
        ).fetchall()
    return [dict(r._mapping) for r in rows]
