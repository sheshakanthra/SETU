import csv
import io
import os

import httpx
from fastapi import APIRouter, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import text

import audit
from adapters import ADAPTER_REGISTRY, StreamDescriptor
from db import engine

router = APIRouter()

INGEST_BASE_URL = os.environ["INGEST_BASE_URL"]

GUJARAT_DEFAULT = (22.2587, 71.1924)

# (keyword, lat, lng) — matched as a case-insensitive substring of the
# catalogue's free-text "location" field. First match wins, so put more
# specific landmarks before generic city names.
LOCATION_LOOKUP = [
    ("chiman bhai", 23.0280, 72.5800),
    ("janpath", 23.0225, 72.5714),
    ("ongc", 23.1050, 72.5800),
    ("paldi", 23.0166, 72.5565),
    ("visat", 23.1000, 72.5730),
    ("cn vidhyalaya", 23.0250, 72.5650),
    ("suvidha park", 23.0110, 72.4750),
    ("delight", 23.0225, 72.5714),
    ("gir-somnath", 20.9159, 70.3629),
    ("gir somnath", 20.9159, 70.3629),
    ("junagadh", 21.5222, 70.4579),
    ("adalaj", 23.1667, 72.5833),
    ("rajkot", 22.3039, 70.8022),
    ("navsari", 20.8167, 72.9167),
    ("patan", 23.8500, 72.1200),
    ("dehgam", 23.1667, 72.8167),
    ("bilimora", 20.7500, 72.9500),
    ("gandhidham", 23.0800, 70.1300),
]


def _jitter(seed: int) -> tuple[float, float]:
    """Small deterministic offset so cameras sharing a city/landmark don't stack."""
    return (((seed * 37) % 21 - 10) / 1000.0, ((seed * 53) % 21 - 10) / 1000.0)


def geocode(location: str, seed: int) -> tuple[float, float, bool]:
    loc = location.lower()
    for keyword, lat, lng in LOCATION_LOOKUP:
        if keyword in loc:
            geocoded = True
            break
    else:
        lat, lng = GUJARAT_DEFAULT
        geocoded = False
    dlat, dlng = _jitter(seed)
    return lat + dlat, lng + dlng, geocoded


def fetch_catalogue() -> list[dict]:
    resp = httpx.get(f"{INGEST_BASE_URL}/api/ingest", timeout=15)
    resp.raise_for_status()
    return resp.json()["cameras"]


def sync_cameras() -> dict:
    cameras = fetch_catalogue()
    added = 0
    updated = 0
    with engine.begin() as conn:
        for cam in cameras:
            lat, lng, geocoded = geocode(cam["location"], cam["number"])
            params = {
                "ext_ref": cam["id"],
                "name": cam["name"],
                "location_raw": cam["location"],
                "codec": cam["codec"] or None,
                "live_status": cam["live"],
                "width": cam["width"] or None,
                "height": cam["height"] or None,
                "fps": cam["fps"] or None,
                "bitrate_kbps": cam["bitrate_kbps"] or None,
                "rtsp_url": cam["rtsp_url"],
                "whep_url": cam["webrtc_url"],
                "hls_url": cam["hls_live_url"],
                "geocoded": geocoded,
                "lng": lng,
                "lat": lat,
            }
            existing = conn.execute(
                text("SELECT id FROM camera WHERE ext_ref = :ext_ref"),
                {"ext_ref": cam["id"]},
            ).fetchone()
            if existing:
                conn.execute(
                    text(
                        """
                        UPDATE camera SET
                            name = :name,
                            location_raw = :location_raw,
                            codec = :codec,
                            live_status = :live_status,
                            width = :width,
                            height = :height,
                            fps = :fps,
                            bitrate_kbps = :bitrate_kbps,
                            rtsp_url = :rtsp_url,
                            whep_url = :whep_url,
                            hls_url = :hls_url,
                            geocoded = :geocoded,
                            geom = ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography,
                            last_seen_at = now()
                        WHERE ext_ref = :ext_ref
                        """
                    ),
                    params,
                )
                updated += 1
            else:
                conn.execute(
                    text(
                        """
                        INSERT INTO camera (
                            ext_ref, name, location_raw, camera_type, protocol,
                            codec, live_status, width, height, fps, bitrate_kbps,
                            rtsp_url, whep_url, hls_url, geocoded, geom,
                            status, last_seen_at
                        ) VALUES (
                            :ext_ref, :name, :location_raw, 'ip', 'rtsp',
                            :codec, :live_status, :width, :height, :fps, :bitrate_kbps,
                            :rtsp_url, :whep_url, :hls_url, :geocoded,
                            ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography,
                            'active', now()
                        )
                        """
                    ),
                    params,
                )
                added += 1

    audit.log_action("registry_sync", {"added": added, "updated": updated, "total": len(cameras)})
    return {"added": added, "updated": updated, "total": len(cameras)}


CAMERA_SELECT = """
    SELECT
        id, ext_ref, department_id, name, location_raw,
        ST_Y(geom::geometry) AS lat, ST_X(geom::geometry) AS lng, geocoded,
        camera_type, vendor, codec, protocol, rtsp_url, whep_url, hls_url,
        width, height, fps, bitrate_kbps, live_status, storage_type,
        retention_days, status, last_seen_at
    FROM camera
"""


def _row_to_dict(row) -> dict:
    return dict(row._mapping)


@router.post("/registry/sync")
def registry_sync():
    return sync_cameras()


@router.get("/cameras")
def list_cameras(bbox: str | None = None, codec: str | None = None, live: bool | None = None):
    where = []
    params: dict = {}
    if bbox:
        min_lon, min_lat, max_lon, max_lat = (float(v) for v in bbox.split(","))
        where.append(
            "ST_Intersects(geom, ST_MakeEnvelope(:min_lon, :min_lat, :max_lon, :max_lat, 4326)::geography)"
        )
        params.update(min_lon=min_lon, min_lat=min_lat, max_lon=max_lon, max_lat=max_lat)
    if codec:
        where.append("codec = :codec")
        params["codec"] = codec
    if live is not None:
        where.append("live_status = :live")
        params["live"] = live

    sql = CAMERA_SELECT
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id"

    with engine.connect() as conn:
        rows = conn.execute(text(sql), params).fetchall()
    return [_row_to_dict(r) for r in rows]


class CameraIn(BaseModel):
    name: str
    location: str
    department_id: int | None = None
    camera_type: str = "ip"
    vendor: str | None = None
    codec: str | None = None
    protocol: str = "rtsp"
    rtsp_url: str | None = None
    lat: float | None = None
    lng: float | None = None


@router.post("/cameras")
def create_camera(cam: CameraIn):
    lat, lng = cam.lat, cam.lng
    geocoded = lat is not None and lng is not None
    if lat is None or lng is None:
        lat, lng, geocoded = geocode(cam.location, hash(cam.name) % 1000)

    with engine.begin() as conn:
        row = conn.execute(
            text(
                """
                INSERT INTO camera (
                    name, location_raw, department_id, camera_type, vendor,
                    codec, protocol, rtsp_url, geocoded, geom, status
                ) VALUES (
                    :name, :location, :department_id, :camera_type, :vendor,
                    :codec, :protocol, :rtsp_url, :geocoded,
                    ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography, 'active'
                )
                RETURNING id
                """
            ),
            {**cam.model_dump(exclude={"lat", "lng"}), "geocoded": geocoded, "lat": lat, "lng": lng},
        ).fetchone()
    return {"id": row[0], "lat": lat, "lng": lng, "geocoded": geocoded}


@router.post("/cameras/bulk")
async def bulk_import_cameras(file: UploadFile):
    """CSV columns: name, location, department_code, camera_type, vendor,
    codec, protocol, rtsp_url, lat (optional), lng (optional)."""
    content = (await file.read()).decode("utf-8")
    reader = csv.DictReader(io.StringIO(content))
    added = 0
    with engine.begin() as conn:
        for row in reader:
            lat = float(row["lat"]) if row.get("lat") else None
            lng = float(row["lng"]) if row.get("lng") else None
            geocoded = lat is not None and lng is not None
            if not geocoded:
                lat, lng, geocoded = geocode(row["location"], added)

            department_id = None
            if row.get("department_code"):
                dept = conn.execute(
                    text("SELECT id FROM department WHERE code = :code"),
                    {"code": row["department_code"]},
                ).fetchone()
                department_id = dept[0] if dept else None

            conn.execute(
                text(
                    """
                    INSERT INTO camera (
                        name, location_raw, department_id, camera_type, vendor,
                        codec, protocol, rtsp_url, geocoded, geom, status
                    ) VALUES (
                        :name, :location, :department_id, :camera_type, :vendor,
                        :codec, :protocol, :rtsp_url, :geocoded,
                        ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography, 'active'
                    )
                    """
                ),
                {
                    "name": row["name"],
                    "location": row["location"],
                    "department_id": department_id,
                    "camera_type": row.get("camera_type") or "ip",
                    "vendor": row.get("vendor"),
                    "codec": row.get("codec"),
                    "protocol": row.get("protocol") or "rtsp",
                    "rtsp_url": row.get("rtsp_url"),
                    "geocoded": geocoded,
                    "lat": lat,
                    "lng": lng,
                },
            )
            added += 1
    return {"added": added}


@router.get("/coverage/gaps")
def coverage_gaps():
    # Real PostGIS buffer/union gap analysis lands with the nice-to-have pass.
    return []


@router.get("/adapters")
def list_adapters():
    return [
        {"vendor_id": vendor_id, "capabilities": sorted(c.value for c in adapter.capabilities())}
        for vendor_id, adapter in ADAPTER_REGISTRY.items()
    ]


@router.get("/cameras/{camera_id}/stream")
def camera_stream(camera_id: int):
    with engine.connect() as conn:
        row = conn.execute(text("SELECT * FROM camera WHERE id = :id"), {"id": camera_id}).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="camera not found")
    cam = row._mapping

    protocol = cam["protocol"] or "rtsp"
    adapter = ADAPTER_REGISTRY.get(protocol)
    if adapter is None:
        raise HTTPException(status_code=422, detail=f"no adapter registered for protocol '{protocol}'")

    descriptor = StreamDescriptor(endpoint=cam["rtsp_url"], protocol=protocol, vendor_id=adapter.vendor_id)
    normalized = adapter.open(descriptor)

    return {
        "camera_id": camera_id,
        "rtsp_url": normalized.internal_rtsp_url,
        "whep_url": cam["whep_url"],
        "hls_url": f"{INGEST_BASE_URL}{cam['hls_url']}" if cam["hls_url"] else None,
    }
