"""Builds the FastAPI app. This is the entry point uvicorn runs: `uvicorn app.main:app`."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.analytics.dispatcher import Dispatcher, build_client
from app.auth import verify_csrf
from app.config import settings
from app.db import SessionLocal, engine, init_db
from app.routes import account, checkout, rewards, shop

log = logging.getLogger(__name__)

if not settings.session_secret:
    raise RuntimeError("SESSION_SECRET is not set. Copy .env.example to .env and fill it in.")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db(engine)  # create any missing tables on startup
    dispatcher = None
    if settings.amplitude_api_key:
        client = build_client(settings.amplitude_api_key, settings.app_env)
        dispatcher = Dispatcher(SessionLocal, client)
        dispatcher.start()
    else:
        log.warning("AMPLITUDE_API_KEY is not set: server events stay in the outbox, unsent.")
    yield
    if dispatcher is not None:
        await dispatcher.stop()  # stop the loop, then flush the SDK


# verify_csrf runs before every route; it only acts on state-changing methods.
app = FastAPI(title="PantryRun", lifespan=lifespan, dependencies=[Depends(verify_csrf)])

# Signed session cookie: HttpOnly and SameSite=Lax are set by Starlette; Secure when hosted.
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    same_site="lax",
    https_only=settings.https_only,
)

app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
app.include_router(shop.router)
app.include_router(account.router)
app.include_router(checkout.router)
app.include_router(rewards.router)


@app.get("/health")
def health() -> dict[str, str]:
    """Tell a container host or a test that the app is up."""
    return {"status": "ok"}
