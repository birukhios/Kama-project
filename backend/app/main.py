import json
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from .api import router
from .config import get_settings
from .db import Base, SessionLocal, engine
from .reviews import router as reviews_router
from .seed import seed

settings = get_settings()


class JsonFormatter(logging.Formatter):
    def format(self, r: logging.LogRecord) -> str:
        return json.dumps({"t": self.formatTime(r), "level": r.levelname, "logger": r.name, "msg": r.getMessage()})


handler = logging.StreamHandler()
handler.setFormatter(JsonFormatter())
logging.basicConfig(level=settings.log_level, handlers=[handler], force=True)
log = logging.getLogger("radar")


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)  # Alembic migrations take over once the schema is frozen
    if settings.seed_on_start:
        with SessionLocal() as db:
            seed(db)
    if not settings.api_keys and not settings.oidc_issuer:
        log.warning("No API keys or OIDC configured: running in open development mode")
    yield


app = FastAPI(title="Project Radar", version="0.1.0", lifespan=lifespan)
app.include_router(router)
app.include_router(reviews_router)

try:
    from prometheus_fastapi_instrumentator import Instrumentator

    Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)
except ImportError:  # metrics are optional
    pass


@app.middleware("http")
async def headers_and_timing(request: Request, call_next):
    t = time.perf_counter()
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    if request.url.path.startswith("/api"):
        log.info("%s %s %s %.0fms", request.method, request.url.path, resp.status_code, (time.perf_counter() - t) * 1000)
    return resp


WEB = Path(__file__).resolve().parents[2] / "web"
if WEB.exists():
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
