# SETU — Build Plan (plan.md)

> Statewide Edge-Tiered Unification for CCTV — Gujarat Police Innovation Challenge 2026
> Category 1 (Academic / Student) · Model 1 + Model 3 + Distributed Edge Inference

## 0. Purpose of this document

This is a **vertical-slice build plan**, not the statewide design (that lives in the
HLD). The goal is a **real, running prototype** that demonstrates the two scored
capabilities on the provided feeds, and that produces the three still-missing
submission artifacts:

1. Government-feed demo video (the scored gate — criterion 01)
2. Screenshots of the running platform
3. A public GitHub repo

Everything is ordered so a **recordable end-to-end demo exists as early as possible**.
Polish is deliberately last. If time runs out, we cut features from the top of the
"nice-to-have" list, never from the critical path.

---

## 1. Scope — what this slice must prove

The evaluation hands us a plate number and ~50 mixed cameras. The slice must:

- [ ] Onboard heterogeneous feeds onto **one platform** (Model 3 adapter proof)
- [ ] Show them on a **GIS map + registry** (Model 1 proof)
- [ ] Run **live ANPR** continuously on the feeds and index every read
- [ ] Given a plate, return a **timestamped route across cameras** on the map
- [ ] Cross-reference feeds against a **watchlist** and raise a **real-time alert**
- [ ] Export a **detection report** (CSV/PDF) with plates + timestamps

Out of scope for the slice (documented in HLD, not built now): face recognition,
K3s edge fleet, Triton, mTLS, OpenBao, full RBAC. Stubs and single-node are fine.

---

## 2. Locked tech stack (prototype tier)

Keep it to what runs on one machine and records well. Everything open-source.

| Layer | Choice | Why (prototype) |
|---|---|---|
| Detection + ANPR | **YOLO (ultralytics) + fast-plate-ocr / PaddleOCR** | One `pip install`, GPU or CPU, good enough for demo |
| Tracking | **ByteTrack (built into ultralytics `.track()`)** | Zero extra wiring; gives track IDs for multi-frame vote |
| Stream ingest | **OpenCV VideoCapture (RTSP)** + **MediaMTX** relay | Simplest path; MediaMTX also serves the video wall |
| Backend/API | **FastAPI + Uvicorn** | Async, WebSocket for alerts, one language with the AI |
| Event/index DB | **PostgreSQL + PostGIS + pgvector + pg_trgm** (single container) | One DB does geometry, fuzzy plate search, embeddings |
| Message flow | **In-process asyncio queue** (Kafka is the scaled design) | No broker to run on demo day; swap-in documented |
| Frontend | **React + Vite + MapLibre GL + Leaflet fallback** | Fast dev, WebGL map, renders many markers |
| Reachability | **OSRM demo server or precomputed matrix JSON** | Only need the 50-camera matrix for the demo |
| Packaging | **Docker Compose** (db + api + web + mediamtx) | `docker compose up` = whole demo, records cleanly |

> The scaled equivalents (Kafka, Triton, K3s, mTLS) are named in the HLD as the
> production path. The prototype uses the single-node equivalents above so it
> actually runs today.

---

## 3. Repository layout

```
setu/
├── docker-compose.yml          # db + api + web + mediamtx, one command
├── README.md                   # what it is, how to run, screenshots
├── plan.md                     # this file
├── db/
│   └── init.sql                # PostGIS + pgvector + pg_trgm, schema, seed
├── api/                        # FastAPI
│   ├── main.py                 # app, routers, WebSocket /ws/alerts
│   ├── registry.py             # cameras CRUD, bulk CSV import, gap stub
│   ├── adapters/               # Model 3 proof
│   │   ├── base.py             # CameraAdapter protocol
│   │   ├── rtsp.py  onvif.py  mjpeg.py  file.py
│   ├── edge/
│   │   ├── worker.py           # decode → detect → track → ANPR → emit event
│   │   ├── anpr.py             # localize, ocr, multi-frame vote
│   │   └── fuzzy.py            # confusion-cost plate matching
│   ├── route.py                # plate → reachability-validated path
│   ├── watchlist.py            # bloom + fuzzy match → alert
│   ├── report.py               # CSV/PDF detection export
│   └── models.py               # SQLAlchemy models
├── web/                        # React + Vite
│   └── src/
│       ├── pages/  Map.tsx  Search.tsx  Wall.tsx  Alerts.tsx  Health.tsx
│       └── lib/api.ts  ws.ts
└── data/
    ├── cameras.csv             # the ~50 provided cameras (from Resources)
    ├── watchlist.csv           # representative VAHAN-shaped list (incl. target plate)
    └── travel_matrix.json      # OSRM pairwise times for the 50 cameras
```

---

## 4. Critical path (do these in order — demo exists after step 6)

Each step ends in something visible/recordable. Do not start a step before the one
above it works.

**Step 1 — Infra up (30 min).**
`docker compose up` brings PostgreSQL(+PostGIS/pgvector/pg_trgm), MediaMTX, and empty
API/web shells. `db/init.sql` creates the schema and seeds departments.
_Done when:_ `/health` returns 200 and DB has tables.

**Step 2 — Registry + map (45 min).**
Camera model + `POST /cameras`, `POST /cameras/bulk` (CSV), `GET /cameras`. Load
`data/cameras.csv`. React map plots every camera with department/status colour.
_Done when:_ all provided cameras appear on the GIS map. **← Screenshot #1**

**Step 3 — Adapter layer + one live feed (45 min).**
`CameraAdapter` protocol + `rtsp.py`, `file.py`, `onvif.py`. Each normalises to an
internal RTSP URL via MediaMTX. Video wall grid pulls at least two different source
types.
_Done when:_ two feeds of different types show in one grid. **← Screenshot #2**

**Step 4 — Edge worker + live ANPR (90 min). HIGHEST VALUE.**
`edge/worker.py`: OpenCV read → YOLO `.track()` → per-track plate crop → OCR →
multi-frame majority vote → write `vehicle_event` row (plate_norm, ts, camera_id,
conf, crop path, embedding optional). Draw bbox + plate on the frame for the demo.
_Done when:_ plates from a live/recorded feed land in the DB and render on screen.
**← this is the core of the demo video.**

**Step 5 — Watchlist + real-time alert (45 min).**
`watchlist.py` consumes each event, checks against `data/watchlist.csv` (Bloom +
fuzzy), and on a match pushes to `/ws/alerts`. React Alerts panel shows it live.
Put the evaluation's target plate in the watchlist for the own-feed demo.
_Done when:_ a matching plate fires a visible alert. **← Screenshot #3**

**Step 6 — Route reconstruction (60 min).**
`route.py`: `GET /route?plate=&from=&to=`. Exact + fuzzy (`fuzzy.py`) lookup, order
by time, gate each hop with `travel_matrix.json`, mark inferred gaps. React Search
page draws the polyline + timeline + hop cards.
_Done when:_ a plate returns a plotted, timestamped route. **← Screenshot #4**
**★ END-TO-END DEMO NOW EXISTS — record a first cut immediately as insurance.**

**Step 7 — Detection report export (20 min).**
`report.py`: `GET /report.csv` and `/report.pdf` — detected plates + timestamps +
cameras. Required for the government-feed submission.
_Done when:_ report downloads with real rows. **← Screenshot #5**

---

## 5. Nice-to-have (only if the critical path is done)

Cut from the top if time is short. Each maps to a bonus-scoring criterion.

1. **Cloned-plate flag** — impossibly-close pair in `route.py` → distinct alert.
2. **Re-ID gap fill** — OSNet embedding into pgvector; fill unreadable hops.
3. **Health poller** — per-camera reachable/fps, Health page. **← Screenshot #6**
4. **Coverage gap analysis** — PostGIS buffer/union report on the map.
5. **Audit log** — hash-chained query log + Audit page.
6. **RBAC stub** — department-scoped filter on `GET /cameras`.

---

## 6. Demo recording plan (the scored gate)

Record two videos. Both must show a **real backend** — logs/terminal beside the UI.
Mock-ups are explicitly rejected.

**A. Own-feed demo (2–3 min):**
1. `docker compose up` — show services starting (proves real backend).
2. Registry map with cameras onboarded.
3. Live ANPR on a feed — bbox + plate drawn, DB rows appearing in a tailed log.
4. Target plate crosses → watchlist alert fires on screen.
5. Enter the plate in Search → route plots on the map with timestamps.
6. Download the detection report.

**B. Government-feed demo:**
- Point `data/cameras.csv` at the provided ~50 feeds from the Resources page.
- Onboard them, show live/recorded viewing + ANPR output.
- Screen-record + export the report showing detected plates with timestamps.

Upload both to Drive (Anyone-with-link Viewer) **and** YouTube (Unlisted).

---

## 7. Screenshot capture list (Screenshots Folder field)

Grab these as each step completes (don't leave to the end):
`01_registry_map.png` · `02_video_wall.png` · `03_alert_fired.png` ·
`04_route_reconstruction.png` · `05_detection_report.png` · `06_health.png` (if built)

---

## 8. GitHub repo (Any other document field)

1. `git init`, push to a **public** repo `setu-gujarat-sentinel`.
2. README: one-paragraph what/why, the architecture diagram, `docker compose up`
   run steps, and the six screenshots embedded.
3. Include `plan.md`, `db/init.sql`, `api/`, `web/`, and `data/*.csv` (sanitised —
   no real credentials; camera passwords via env vars only).
4. Put the repo URL + hosted URL + test login in the form's "Any other document".

---

## 9. Time budget (last-day reality)

| Block | Steps | Cost |
|---|---|---|
| Critical path to demo | 1–6 | ~5.5 h |
| Report + first video | 7 + record | ~1 h |
| Screenshots + README + push | 7–8 | ~1 h |
| Buffer / one nice-to-have | 5 | ~1 h |

**Rule:** feature-freeze the moment a full demo is recorded. A rough end-to-end
recording in hand beats a polished half-system with no video. Record early, record
often, improve only after insurance exists.

---

## 10. Definition of done (submission-ready)

- [ ] Own-feed demo video recorded and linked
- [ ] Government-feed demo video recorded and linked
- [ ] 5–6 screenshots in a shared folder
- [ ] Public GitHub repo with README + run instructions
- [ ] All Drive links verified in an incognito window
- [ ] Presentation, HLD, Workflow diagram already linked (done)