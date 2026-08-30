import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

import audit
import health as health_mod
import registry
import report
import route
import watchlist
from db import engine
from edge.worker import router as edge_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    with engine.begin() as conn:
        count = conn.execute(text("SELECT count(*) FROM camera")).scalar()
    if count == 0:
        registry.sync_cameras()

    watchlist.broadcaster.set_loop(asyncio.get_running_loop())
    watchlist.load_watchlist()
    route.build_travel_matrix()
    health_mod.poller.start()

    yield

    health_mod.poller.stop()


app = FastAPI(title="SETU API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(registry.router)
app.include_router(edge_router)
app.include_router(watchlist.router)
app.include_router(route.router)
app.include_router(report.router)
app.include_router(health_mod.router)
app.include_router(audit.router)


@app.get("/health")
def health():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
        rows = conn.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name IN ('camera', 'department')"
            )
        ).fetchall()
    return {"status": "ok", "db": "connected", "tables": sorted(r[0] for r in rows)}
