"""
Route reconstruction (plan.md step 6).

HLD-alignment note: the production design (see HLD) calls for an OSRM
road-network matrix for reachability gating. We don't have road-network data
for these specific camera sites, so this prototype substitutes a haversine
straight-line distance between geocoded camera positions, divided by an
assumed urban travel speed, as the minimum physically-possible transit time
between two cameras. It's a reasonable stand-in for demo-scale reachability
gating, not a routing engine — swap in the real OSRM matrix for production.
"""

import json
import math
import os

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import text as sqltext

import audit
from db import DATA_DIR, engine
from edge.fuzzy import normalize_plate, similarity

router = APIRouter()

TRAVEL_MATRIX_PATH = os.path.join(DATA_DIR, "travel_matrix.json")
ASSUMED_SPEED_KMH = 30.0
ROUTE_FUZZY_THRESHOLD = 0.75
GAP_MULTIPLIER = 3.0       # elapsed > this many times the min transit => flag as a gap
CLONE_TOLERANCE = 0.9      # elapsed < min transit * this => physically impossible => cloned-suspect

_travel_matrix: dict[str, dict[str, dict]] | None = None


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def build_travel_matrix() -> dict:
    """Recompute the pairwise camera travel-time matrix from current camera
    geometry and write it to data/travel_matrix.json."""
    with engine.connect() as conn:
        rows = conn.execute(
            sqltext(
                "SELECT id, ST_Y(geom::geometry) AS lat, ST_X(geom::geometry) AS lng "
                "FROM camera WHERE geom IS NOT NULL"
            )
        ).fetchall()

    cameras = [(r.id, r.lat, r.lng) for r in rows]
    matrix: dict[str, dict[str, dict]] = {}
    for cam_a_id, lat_a, lng_a in cameras:
        matrix[str(cam_a_id)] = {}
        for cam_b_id, lat_b, lng_b in cameras:
            if cam_a_id == cam_b_id:
                continue
            dist_km = _haversine_km(lat_a, lng_a, lat_b, lng_b)
            min_transit_sec = dist_km / ASSUMED_SPEED_KMH * 3600.0
            matrix[str(cam_a_id)][str(cam_b_id)] = {
                "distance_km": round(dist_km, 3),
                "min_transit_sec": round(min_transit_sec, 1),
            }

    payload = {"speed_kmh": ASSUMED_SPEED_KMH, "camera_count": len(cameras), "matrix": matrix}
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(TRAVEL_MATRIX_PATH, "w") as f:
        json.dump(payload, f, indent=2)

    global _travel_matrix
    _travel_matrix = matrix
    return payload


def _get_matrix() -> dict:
    global _travel_matrix
    if _travel_matrix is None:
        if os.path.exists(TRAVEL_MATRIX_PATH):
            with open(TRAVEL_MATRIX_PATH) as f:
                _travel_matrix = json.load(f)["matrix"]
        else:
            build_travel_matrix()
    return _travel_matrix


def _min_transit_sec(camera_a: int, camera_b: int) -> float | None:
    if camera_a == camera_b:
        return 0.0
    entry = _get_matrix().get(str(camera_a), {}).get(str(camera_b))
    return entry["min_transit_sec"] if entry else None


@router.get("/route/plates-seen")
def plates_seen(limit: int = 50):
    with engine.connect() as conn:
        rows = conn.execute(
            sqltext(
                """
                SELECT plate_text, count(*) AS event_count, max(ts_first) AS last_seen
                FROM vehicle_event
                WHERE plate_text IS NOT NULL
                GROUP BY plate_text
                ORDER BY event_count DESC, last_seen DESC
                LIMIT :limit
                """
            ),
            {"limit": limit},
        ).fetchall()
    return [
        {"plate_text": r.plate_text, "event_count": r.event_count, "last_seen": r.last_seen.isoformat()}
        for r in rows
    ]


@router.get("/route")
def route(
    plate: str,
    from_: str | None = Query(None, alias="from"),
    to: str | None = None,
    camera_ids: str | None = None,
):
    plate_norm = normalize_plate(plate)
    if not plate_norm:
        raise HTTPException(status_code=422, detail="plate is required")

    # Backstop: treat blank from/to (e.g. an unfilled form field) as unset,
    # not as a literal empty-string timestamp filter that would match nothing.
    from_ = from_ or None
    to = to or None

    where = ["plate_text IS NOT NULL"]
    params: dict = {}
    if from_:
        where.append("ts_first >= :from_")
        params["from_"] = from_
    if to:
        where.append("ts_first <= :to")
        params["to"] = to
    if camera_ids:
        params["camera_ids"] = [int(c) for c in camera_ids.split(",") if c.strip()]
        where.append("camera_id = ANY(:camera_ids)")

    sql = f"""
        SELECT ve.id AS event_id, ve.camera_id, ve.ts_first, ve.plate_text, ve.plate_conf,
               c.name AS camera_name, ST_Y(c.geom::geometry) AS lat, ST_X(c.geom::geometry) AS lng
        FROM vehicle_event ve
        JOIN camera c ON c.id = ve.camera_id
        WHERE {' AND '.join(where)}
        ORDER BY ve.ts_first ASC
    """
    with engine.connect() as conn:
        rows = conn.execute(sqltext(sql), params).fetchall()

    hops = []
    for r in rows:
        score = similarity(plate_norm, r.plate_text)
        if score < ROUTE_FUZZY_THRESHOLD:
            continue
        hops.append(
            {
                "event_id": r.event_id,
                "camera_id": r.camera_id,
                "camera_name": r.camera_name,
                "lat": r.lat,
                "lng": r.lng,
                "ts_first": r.ts_first,
                "plate_text": r.plate_text,
                "plate_conf": r.plate_conf,
                "match_type": "exact" if r.plate_text == plate_norm else "fuzzy",
                "match_score": round(score, 3),
                "cloned_suspect": False,
                "gap_before": False,
            }
        )

    # Reachability gating between consecutive hops.
    for i in range(1, len(hops)):
        prev, curr = hops[i - 1], hops[i]
        if prev["camera_id"] == curr["camera_id"]:
            continue  # re-appearance at the same site isn't "travel"
        min_transit = _min_transit_sec(prev["camera_id"], curr["camera_id"])
        if min_transit is None:
            continue
        elapsed = (curr["ts_first"] - prev["ts_first"]).total_seconds()
        if elapsed < min_transit * CLONE_TOLERANCE:
            prev["cloned_suspect"] = True
            curr["cloned_suspect"] = True
        elif min_transit > 0 and elapsed > min_transit * GAP_MULTIPLIER:
            curr["gap_before"] = True

    polyline = [[h["lng"], h["lat"]] for h in hops]
    for h in hops:
        h["ts_first"] = h["ts_first"].isoformat()

    audit.log_action("route_query", {"plate": plate_norm, "hop_count": len(hops)})

    return {"plate_query": plate_norm, "hop_count": len(hops), "hops": hops, "polyline": polyline}
