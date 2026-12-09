from __future__ import annotations

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import auth, dashboard, historical, ipos, reports, screener, workspace
from app.core.config import get_settings
from app.core.database import SessionLocal, init_db
from app.core.logging import logger
from app.core.security import hash_password
from app.models import AlertPreference, User
from app.services.automation import bootstrap_if_empty_async
from app.tasks.scheduler import get_scheduler_status, start_scheduler, stop_scheduler

settings = get_settings()


def _seed_default_analyst() -> None:
    db = SessionLocal()
    try:
        email = settings.DEFAULT_ADMIN_EMAIL.lower()
        existing = db.query(User).filter(User.email == email).first()
        if not existing:
            user = User(
                email=email,
                full_name="Local IPO Workspace",
                hashed_password=hash_password(settings.DEFAULT_ADMIN_PASSWORD),
                role="admin",
            )
            db.add(user)
            db.flush()
            db.add(AlertPreference(user_id=user.id))
            db.commit()
            logger.info(f"Initialized local analyst workspace: {email}")
    except Exception as exc:
        logger.warning(f"Default user seed skipped: {exc}")
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    _seed_default_analyst()
    if settings.AUTO_BOOTSTRAP_ON_EMPTY_DB:
        bootstrap_if_empty_async()
    if settings.ENABLE_SCHEDULER:
        start_scheduler()
    yield
    stop_scheduler()


app = FastAPI(
    title=settings.APP_NAME,
    version="1.1.0",
    description="Self-Operating Indian IPO Intelligence, Evaluation Framework, Listing Prediction & Backtesting Platform",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

API_PREFIX = "/api/v1"
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(dashboard.router, prefix=API_PREFIX)
app.include_router(ipos.router, prefix=API_PREFIX)
app.include_router(screener.router, prefix=API_PREFIX)
app.include_router(reports.router, prefix=API_PREFIX)
app.include_router(historical.router, prefix=API_PREFIX)
app.include_router(workspace.router, prefix=API_PREFIX)


@app.api_route("/health", methods=["GET", "HEAD"])
def health_check():
    cfg = get_settings()
    return {
        "status": "ok",
        "app": cfg.APP_NAME,
        "database": "sqlite" if cfg.is_sqlite else "postgresql",
        "gemini_configured": bool(cfg.resolved_gemini_api_key),
        "scheduler": get_scheduler_status(),
    }
