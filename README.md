# SETU — Statewide Edge-Tiered Unification for CCTV

SETU is a working prototype built for the Gujarat Police Innovation Challenge 2026
(Category 1, Model 1 + Model 3 + Distributed Edge Inference). It onboards heterogeneous
camera feeds onto one platform, runs live ANPR on them, cross-references reads against a
watchlist with real-time alerting, reconstructs a vehicle's timestamped route across
cameras, and exports a detection report — all running on a single machine via
`docker compose up`. See [plan.md](plan.md) for the full build plan and the design
rationale behind every stack choice.

## Architecture

```
┌─────────────┐      ┌──────────────────────────────────────────────┐      ┌──────────┐
│  Camera      │      │                    api (FastAPI)              │      │          │
│  sources     │      │                                                │      │ web      │
│  (RTSP/ONVIF/│─────▶│ adapters/  → registry.py → camera table        │◀────▶│ React +  │
│  MJPEG/file) │      │ edge/worker.py: decode → YOLO11n.track()       │      │ Vite +   │
└──────────────┘      │   → ANPR (fast-plate-ocr) → vote → vehicle_event      MapLibre  │
                       │ watchlist.py: bloom + fuzzy → alert → /ws/alerts│      │  Map /   │
┌──────────────┐      │ route.py: fuzzy expansion + haversine gating   │      │  Video   │
│  MediaMTX    │◀────▶│   → /route                                     │      │  Wall /  │
│  (adapter     │      │ report.py: /report.csv, /report.pdf            │      │  Alerts /│
│   relay)      │      └──────────────────────────────────────────────┘      │  Search  │
└──────────────┘                          │                                   └──────────┘
                                           ▼
                              ┌────────────────────────┐
                              │ PostgreSQL + PostGIS +  │
                              │ pgvector + pg_trgm      │
                              └────────────────────────┘
```

Each layer is the single-node stand-in for a scaled-out production component — see
plan.md §2 for the full mapping (e.g. an in-process asyncio/thread queue here stands in
for Kafka; a haversine + assumed-speed matrix in `route.py` stands in for an OSRM
road-network matrix). Those substitutions are called out in code comments at the point
they're made.

## Running it

```bash
git clone <this-repo-url> setu && cd setu
cp .env.example .env   # then fill in real values — see below
docker compose up -d --build
```

First boot builds the `api` image (PyTorch/YOLO/OpenCV/OCR — several minutes, one-time)
and the `postgres` image (PostGIS + pgvector). Once healthy:

- API: `http://localhost:8001` (`GET /health` should return `{"status":"ok",...}`)
- Web: `http://localhost:5173`

Camera onboarding and the watchlist load automatically on first boot. To start live ANPR
on a camera:

```bash
curl -X POST http://localhost:8001/edge/start/13
docker compose logs -f api   # watch it connect, detect, and vote
```

Up to 3 cameras can run concurrently (`MAX_CONCURRENT_WORKERS` in `edge/worker.py`).

## Environment variables

All required variables are documented with placeholder values in
[`.env.example`](.env.example); copy it to `.env` and fill in the real ones. `.env` is
gitignored — never commit real credentials. Notably:

| Variable | Purpose |
|---|---|
| `POSTGRES_*`, `DATABASE_URL` | Postgres credentials/connection |
| `INGEST_BASE_URL`, `RTSP_BASE`, `WHEP_BASE`, `HLS_BASE` | Camera source gateway |
| `API_PORT`, `VITE_API_BASE_URL`, `VITE_INGEST_BASE_URL` | Service wiring |
| `YOLO_MODEL`, `YOLO_IMGSZ`, `PROCESS_FPS_TARGET` | Edge inference tuning (CPU-only) |

## Repository layout

```
api/            FastAPI backend — registry, adapters, edge inference, watchlist,
                route reconstruction, report export
web/            React + Vite + MapLibre frontend — Map, Video Wall, Alerts, Search
db/init.sql     PostGIS/pgvector/pg_trgm schema
data/           watchlist.csv, generated travel_matrix.json, and (gitignored) crops/
                and annotated/ frames produced at runtime
docker-compose.yml   db + api + web + mediamtx, one command
```

## Screenshots

_Captured from the running platform — see plan.md §7 for the full capture list._

| | |
|---|---|
| **Registry map** — all onboarded cameras on the GIS map | _add screenshot: `01_registry_map.png`_ |
| **Video wall** — live multi-camera grid (WHEP/HLS) | _add screenshot: `02_video_wall.png`_ |
| **Alert fired** — a live watchlist match on the Alerts page | _add screenshot: `03_alert_fired.png`_ |
| **Route reconstruction** — a plate's timestamped path across cameras | _add screenshot: `04_route_reconstruction.png`_ |
| **Detection report** — exported CSV/PDF | _add screenshot: `05_detection_report.png`_ |
