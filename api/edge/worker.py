import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone

os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")

import cv2
from fastapi import APIRouter, HTTPException
from sqlalchemy import text as sqltext
from ultralytics import YOLO

import watchlist
from db import DATA_DIR, engine
from edge.anpr import TrackVote, plate_crop, read_plate

logger = logging.getLogger("setu.edge")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
logger.setLevel(logging.INFO)

# COCO class ids we care about.
VEHICLE_CLASS_IDS = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}

INGEST_BASE_URL = os.environ["INGEST_BASE_URL"]

YOLO_MODEL = os.environ.get("YOLO_MODEL", "yolo11n.pt")
YOLO_IMGSZ = int(os.environ.get("YOLO_IMGSZ", "480"))
PROCESS_FPS_TARGET = float(os.environ.get("PROCESS_FPS_TARGET", "4"))
PROCESS_INTERVAL_MS = 1000.0 / PROCESS_FPS_TARGET

MAX_FRAMES_PER_EVENT = 40         # finalize a long-lived track periodically, not just on exit
WARMUP_FRAMES = 10                # drop the first few frames post-connect (buffered GOP burst)
MAX_CONSECUTIVE_READ_FAILURES = 5  # failures cascade near-instantly once the demuxer's connection dies
ANNOTATED_SAVE_INTERVAL_SEC = 1.0
INITIAL_BACKOFF_SEC = 2.0
MAX_BACKOFF_SEC = 30.0
LOOP_DISCONTINUITY_MS = 2000.0    # pos_msec jumping backward by more than this = scene cut
OPEN_TIMEOUT_MS = 5000            # fail fast per transport attempt, rather than OpenCV's ~30s default
PLATE_CONF_MIN = 0.15             # below this, keep tracking but don't write a vehicle_event

CROPS_DIR = os.path.join(DATA_DIR, "crops")
ANNOTATED_DIR = os.path.join(DATA_DIR, "annotated")

MAX_CONCURRENT_WORKERS = 3


def _open_capture(url: str, timeout_ms: int = OPEN_TIMEOUT_MS) -> cv2.VideoCapture:
    return cv2.VideoCapture(
        url, cv2.CAP_FFMPEG,
        [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, timeout_ms, cv2.CAP_PROP_READ_TIMEOUT_MSEC, timeout_ms],
    )


class CameraWorker:
    def __init__(self, camera_id: int, camera_name: str, rtsp_url: str, hls_url: str | None = None):
        self.camera_id = camera_id
        self.camera_name = camera_name
        self.hls_url = hls_url
        self.active_transport: str | None = None
        self.rtsp_url = rtsp_url

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self.started_at: float | None = None
        self.frames_processed = 0
        self.events_emitted = 0
        self.last_error: str | None = None

    def start(self) -> None:
        self.started_at = time.time()
        self._thread = threading.Thread(target=self._run, name=f"edge-{self.camera_id}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=10)

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # -- main loop -----------------------------------------------------

    def _run(self) -> None:
        model = YOLO(YOLO_MODEL)
        os.makedirs(os.path.join(CROPS_DIR, str(self.camera_id)), exist_ok=True)
        os.makedirs(os.path.join(ANNOTATED_DIR, str(self.camera_id)), exist_ok=True)

        backoff = INITIAL_BACKOFF_SEC
        while not self._stop_event.is_set():
            cap = _open_capture(self.rtsp_url)
            transport = "rtsp"
            if not cap.isOpened():
                cap.release()
                logger.warning("[camera %s:%s] RTSP unreachable, trying HLS fallback", self.camera_id, self.camera_name)
                if self.hls_url:
                    cap = _open_capture(self.hls_url, timeout_ms=OPEN_TIMEOUT_MS * 2)
                    transport = "hls"

            if not cap.isOpened():
                cap.release()
                self.last_error = "connect failed (rtsp and hls)"
                self.active_transport = None
                logger.warning("[camera %s:%s] connect failed, retrying in %.0fs", self.camera_id, self.camera_name, backoff)
                if self._stop_event.wait(timeout=backoff):
                    break
                backoff = min(backoff * 2, MAX_BACKOFF_SEC)
                continue

            if transport == "rtsp":
                # Low-latency tweak for live RTSP only — empirically breaks HLS reads
                # under realistic (throttled) read pacing (demuxer HTTP connection
                # drops with "Error reading HTTP response: End of file").
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            self.active_transport = transport
            self.last_error = None
            logger.info("[camera %s:%s] connected via %s", self.camera_id, self.camera_name, transport.upper())
            backoff = INITIAL_BACKOFF_SEC
            try:
                self._read_loop(cap, model)
            except Exception:
                logger.exception("[camera %s:%s] worker loop crashed, will reconnect", self.camera_id, self.camera_name)
            finally:
                cap.release()

            if self._stop_event.is_set():
                break
            logger.warning("[camera %s:%s] stream dropped, reconnecting in %.0fs", self.camera_id, self.camera_name, backoff)
            if self._stop_event.wait(timeout=backoff):
                break
            backoff = min(backoff * 2, MAX_BACKOFF_SEC)

        logger.info("[camera %s:%s] worker stopped", self.camera_id, self.camera_name)

    def _read_loop(self, cap: cv2.VideoCapture, model: YOLO) -> None:
        active_tracks: dict[int, TrackVote] = {}
        raw_frame_count = 0
        consecutive_failures = 0
        last_pos_ms: float | None = None
        last_processed_pos_ms: float | None = None
        last_annotated_save_ms: float | None = None
        anchor_wall_time: datetime | None = None
        anchor_pos_ms: float | None = None
        persist = True
        used_wallclock_pacing = False

        while not self._stop_event.is_set():
            ok, frame = cap.read()
            if not ok or frame is None:
                consecutive_failures += 1
                if consecutive_failures >= MAX_CONSECUTIVE_READ_FAILURES:
                    logger.warning("[camera %s] %d consecutive read failures, treating as disconnect", self.camera_id, consecutive_failures)
                    break  # fall through to the flush below rather than discarding in-flight votes
                time.sleep(0.2)
                continue
            consecutive_failures = 0
            raw_frame_count += 1

            if raw_frame_count <= WARMUP_FRAMES:
                continue  # drain the post-connect GOP burst without processing it

            pos_ms = cap.get(cv2.CAP_PROP_POS_MSEC)
            if not pos_ms or pos_ms <= 0:
                # This sandbox is expected to expose PTS; fall back to wall-clock
                # pacing only if it genuinely doesn't, so we never stall entirely.
                pos_ms = time.monotonic() * 1000.0
                used_wallclock_pacing = True

            if anchor_wall_time is None:
                anchor_wall_time = datetime.now(timezone.utc)
                anchor_pos_ms = pos_ms
                last_processed_pos_ms = pos_ms - PROCESS_INTERVAL_MS  # process this first frame

            # Loop point / scene cut: PTS jumped backward significantly.
            if last_pos_ms is not None and pos_ms < last_pos_ms - LOOP_DISCONTINUITY_MS:
                logger.info("[camera %s] scene cut detected (pos_msec reset), flushing %d active tracks",
                            self.camera_id, len(active_tracks))
                for track in active_tracks.values():
                    self._emit_event(track)
                active_tracks.clear()
                anchor_wall_time = datetime.now(timezone.utc)
                anchor_pos_ms = pos_ms
                last_processed_pos_ms = pos_ms - PROCESS_INTERVAL_MS
                persist = False  # forces the tracker to reset its internal track-id state

            last_pos_ms = pos_ms

            if pos_ms - last_processed_pos_ms < PROCESS_INTERVAL_MS:
                continue
            last_processed_pos_ms = pos_ms
            self.frames_processed += 1

            event_ts = anchor_wall_time + timedelta(milliseconds=pos_ms - anchor_pos_ms)

            results = model.track(
                frame, persist=persist, classes=list(VEHICLE_CLASS_IDS), conf=0.35,
                imgsz=YOLO_IMGSZ, verbose=False,
            )[0]
            persist = True

            seen_ids: set[int] = set()
            if results.boxes is not None and results.boxes.id is not None:
                boxes = results.boxes.xyxy.cpu().numpy()
                track_ids = results.boxes.id.int().cpu().tolist()
                classes = results.boxes.cls.int().cpu().tolist()

                for box, track_id, cls_id in zip(boxes, track_ids, classes):
                    x1, y1, x2, y2 = (int(v) for v in box)
                    vehicle_class = VEHICLE_CLASS_IDS.get(cls_id, "vehicle")
                    seen_ids.add(track_id)

                    track = active_tracks.get(track_id)
                    if track is None:
                        track = TrackVote(track_id=track_id, vehicle_class=vehicle_class, ts_first=event_ts)
                        active_tracks[track_id] = track

                    crop = plate_crop(frame, (x1, y1, x2, y2))
                    reading = read_plate(crop)
                    track.add_read(reading, crop, ts=event_ts, bbox=(x1, y1, x2, y2))

                    cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 2)
                    label = f"#{track_id} {vehicle_class} {track.leading_text() or '...'}"
                    cv2.putText(frame, label, (x1, max(15, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 2)

            # Tracks no longer visible this frame: they've exited -> finalize.
            for track_id in list(active_tracks.keys()):
                track = active_tracks[track_id]
                if track_id not in seen_ids:
                    self._emit_event(track)
                    del active_tracks[track_id]
                elif track.frames_seen >= MAX_FRAMES_PER_EVENT:
                    self._emit_event(track)
                    active_tracks[track_id] = TrackVote(track_id=track_id, vehicle_class=track.vehicle_class, ts_first=event_ts)

            if last_annotated_save_ms is None or pos_ms - last_annotated_save_ms >= ANNOTATED_SAVE_INTERVAL_SEC * 1000:
                last_annotated_save_ms = pos_ms
                out_path = os.path.join(ANNOTATED_DIR, str(self.camera_id), f"{int(pos_ms)}.jpg")
                cv2.imwrite(out_path, frame)

        # Stream loop exited cleanly (stop requested) — flush what's in flight.
        for track in active_tracks.values():
            self._emit_event(track)
        if used_wallclock_pacing:
            logger.warning("[camera %s] PTS (CAP_PROP_POS_MSEC) was unavailable; paced/timestamped from wall clock instead", self.camera_id)

    # -- event emission -------------------------------------------------

    def _emit_event(self, track: TrackVote) -> None:
        if track.frames_seen == 0:
            return
        plate_text, plate_conf = track.finalize_vote()

        if plate_conf < PLATE_CONF_MIN:
            logger.info(
                "[camera %s] low-confidence, discarded track=%s class=%s plate=%s conf=%.2f frames=%d",
                self.camera_id, track.track_id, track.vehicle_class, plate_text or "?", plate_conf, track.frames_seen,
            )
            return

        crop_rel_path = None
        if track.best_crop is not None:
            fname = f"{track.track_id}_{int(track.ts_first.timestamp())}.jpg"
            full_path = os.path.join(CROPS_DIR, str(self.camera_id), fname)
            cv2.imwrite(full_path, track.best_crop)
            crop_rel_path = os.path.relpath(full_path, DATA_DIR)

        with engine.begin() as conn:
            result = conn.execute(
                sqltext(
                    """
                    INSERT INTO vehicle_event
                        (camera_id, track_id, ts_first, ts_last, vehicle_class,
                         plate_text, plate_conf, frames_voted, bbox, crop_path)
                    VALUES
                        (:camera_id, :track_id, :ts_first, :ts_last, :vehicle_class,
                         :plate_text, :plate_conf, :frames_voted, :bbox, :crop_path)
                    RETURNING id
                    """
                ),
                {
                    "camera_id": self.camera_id,
                    "track_id": track.track_id,
                    "ts_first": track.ts_first,
                    "ts_last": track.ts_last,
                    "vehicle_class": track.vehicle_class,
                    "plate_text": plate_text,
                    "plate_conf": plate_conf,
                    "frames_voted": track.frames_seen,
                    "bbox": list(track.bbox) if track.bbox else None,
                    "crop_path": crop_rel_path,
                },
            )
            event_id = result.scalar_one()
        self.events_emitted += 1
        logger.info(
            "[camera %s] EVENT track=%s class=%s plate=%s conf=%.2f frames=%d",
            self.camera_id, track.track_id, track.vehicle_class, plate_text or "?", plate_conf, track.frames_seen,
        )

        if plate_text:
            watchlist.check_and_alert(event_id, self.camera_id, plate_text)


# -- worker registry / control plane ------------------------------------

_workers: dict[int, CameraWorker] = {}
_workers_lock = threading.Lock()

router = APIRouter()


def _active_count() -> int:
    return sum(1 for w in _workers.values() if w.is_alive())


def start_worker(camera_id: int) -> dict:
    with _workers_lock:
        existing = _workers.get(camera_id)
        if existing and existing.is_alive():
            return {"camera_id": camera_id, "status": "already_running"}

        if _active_count() >= MAX_CONCURRENT_WORKERS:
            raise RuntimeError(f"max {MAX_CONCURRENT_WORKERS} concurrent edge workers already running")

        with engine.connect() as conn:
            row = conn.execute(
                sqltext("SELECT id, name, rtsp_url, hls_url FROM camera WHERE id = :id"), {"id": camera_id}
            ).fetchone()
        if row is None:
            raise ValueError("camera not found")
        if not row.rtsp_url:
            raise ValueError("camera has no rtsp_url")

        hls_url = f"{INGEST_BASE_URL}{row.hls_url}" if row.hls_url else None
        worker = CameraWorker(camera_id=row.id, camera_name=row.name, rtsp_url=row.rtsp_url, hls_url=hls_url)
        worker.start()
        _workers[camera_id] = worker
        return {"camera_id": camera_id, "status": "started"}


def stop_worker(camera_id: int) -> dict:
    with _workers_lock:
        worker = _workers.get(camera_id)
        if not worker or not worker.is_alive():
            return {"camera_id": camera_id, "status": "not_running"}
        worker.stop()
        return {"camera_id": camera_id, "status": "stopped"}


def worker_status() -> list[dict]:
    with _workers_lock:
        return [
            {
                "camera_id": cid,
                "camera_name": w.camera_name,
                "running": w.is_alive(),
                "transport": w.active_transport,
                "frames_processed": w.frames_processed,
                "events_emitted": w.events_emitted,
                "uptime_sec": round(time.time() - w.started_at, 1) if w.started_at else None,
                "last_error": w.last_error,
            }
            for cid, w in _workers.items()
        ]


@router.post("/edge/start/{camera_id}")
def edge_start(camera_id: int):
    try:
        return start_worker(camera_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=429, detail=str(exc))


@router.post("/edge/stop/{camera_id}")
def edge_stop(camera_id: int):
    return stop_worker(camera_id)


@router.get("/edge/status")
def edge_status():
    return worker_status()


@router.get("/events")
def list_events(camera_id: int | None = None, since: str | None = None, limit: int = 200):
    where = []
    params: dict = {"limit": limit}
    if camera_id is not None:
        where.append("camera_id = :camera_id")
        params["camera_id"] = camera_id
    if since:
        where.append("ts_first >= :since")
        params["since"] = since

    sql = "SELECT * FROM vehicle_event"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY ts_first DESC LIMIT :limit"

    with engine.connect() as conn:
        rows = conn.execute(sqltext(sql), params).fetchall()
    return [dict(r._mapping) for r in rows]
