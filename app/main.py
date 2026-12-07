import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import router as api_router
from app.config import get_settings
from app.db import db_is_up
from app.pipeline import startup
from app.pipeline.extract import get_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    if get_settings().process_on_start:
        startup.start_background_ingest()
    yield


app = FastAPI(title="Agent Space bill extraction", version="0.1.0", lifespan=lifespan)
app.include_router(api_router)


@app.get("/api/health")
def health() -> dict:
    return {
        "db": db_is_up(),
        "providers": get_router().status() if get_router() else {},
        "llm_mode": get_settings().llm_mode,
        "ingest": startup.state.snapshot(),
    }
