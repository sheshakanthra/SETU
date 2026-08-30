CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE department (
    id   SERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    code TEXT
);

CREATE TABLE camera (
    id             SERIAL PRIMARY KEY,
    ext_ref        TEXT UNIQUE,              -- id from the sandbox /api/ingest catalogue
    department_id  INTEGER REFERENCES department(id),
    name           TEXT NOT NULL,
    location_raw   TEXT,                     -- catalogue "location" text, ungeocoded
    geom           geography(Point, 4326),
    geocoded       BOOLEAN DEFAULT false,     -- true if geom came from a known landmark, not a default
    camera_type    TEXT,
    vendor         TEXT,
    codec          TEXT,
    protocol       TEXT,
    rtsp_url       TEXT,
    whep_url       TEXT,
    hls_url        TEXT,
    width          INTEGER,
    height         INTEGER,
    fps            NUMERIC,
    bitrate_kbps   NUMERIC,
    live_status    BOOLEAN,
    storage_type   TEXT,
    retention_days INTEGER,
    status         TEXT DEFAULT 'unknown',
    last_seen_at   TIMESTAMPTZ,               -- last health-poll check time
    reachable      BOOLEAN                    -- last health-poll TCP-connect result
);

CREATE INDEX camera_geom_idx ON camera USING GIST (geom);
CREATE INDEX camera_ext_ref_trgm_idx ON camera USING GIN (ext_ref gin_trgm_ops);

INSERT INTO department (name, code) VALUES
    ('Ahmedabad City Police', 'AMC'),
    ('Surat City Police', 'SUR'),
    ('Vadodara City Police', 'VAD'),
    ('Gujarat State Traffic Police', 'GST');

CREATE TABLE vehicle_event (
    id             SERIAL PRIMARY KEY,
    camera_id      INTEGER REFERENCES camera(id),
    track_id       INTEGER NOT NULL,
    ts_first       TIMESTAMPTZ NOT NULL,  -- derived from stream PTS, anchored to wall clock at connect
    ts_last        TIMESTAMPTZ NOT NULL,
    vehicle_class  TEXT,
    plate_text     TEXT,
    plate_conf     REAL,
    frames_voted   INTEGER,
    bbox           INTEGER[4],
    crop_path      TEXT,                  -- relative to DATA_DIR
    created_at     TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX vehicle_event_camera_idx ON vehicle_event (camera_id);
CREATE INDEX vehicle_event_ts_idx ON vehicle_event (ts_first);
CREATE INDEX vehicle_event_plate_trgm_idx ON vehicle_event USING GIN (plate_text gin_trgm_ops);

CREATE TABLE watchlist_vehicle (
    id              SERIAL PRIMARY KEY,
    registration_no TEXT NOT NULL UNIQUE,
    make            TEXT,
    model           TEXT,
    colour          TEXT,
    list_type       TEXT,
    fir_no          TEXT
);

CREATE INDEX watchlist_vehicle_reg_trgm_idx ON watchlist_vehicle USING GIN (registration_no gin_trgm_ops);

CREATE TABLE alert (
    id            SERIAL PRIMARY KEY,
    event_id      INTEGER REFERENCES vehicle_event(id),
    camera_id     INTEGER REFERENCES camera(id),
    plate_text    TEXT,
    matched_plate TEXT,
    list_type     TEXT,
    fir_no        TEXT,
    match_score   REAL,
    created_at    TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX alert_camera_idx ON alert (camera_id);
CREATE INDEX alert_created_at_idx ON alert (created_at);

CREATE TABLE audit_log (
    seq          SERIAL PRIMARY KEY,
    ts           TIMESTAMPTZ NOT NULL DEFAULT now(),
    action       TEXT NOT NULL,
    detail       JSONB,
    prev_hash    TEXT,               -- payload_hash of the previous row, NULL for the first row
    payload_hash TEXT NOT NULL       -- sha256(ts, action, detail, prev_hash) — see api/audit.py
);

CREATE INDEX audit_log_ts_idx ON audit_log (ts);
