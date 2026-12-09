from typing import Generator
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings

settings = get_settings()
db_url = settings.resolved_database_url

if settings.is_sqlite:
    engine = create_engine(
        db_url,
        connect_args={"check_same_thread": False, "timeout": 30},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA busy_timeout=30000;")
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()
else:
    engine = create_engine(
        db_url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
        future=True,
    )

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    """Automatically creates all database tables on startup and ensures modular columns exist."""
    import app.models  # noqa: F401
    from sqlalchemy import text

    Base.metadata.create_all(bind=engine)
    if settings.is_sqlite:
        with engine.begin() as conn:
            cols = {row[1] for row in conn.execute(text("PRAGMA table_info(historical_performances)")).fetchall()}
            for new_col in ("return_180d_pct", "return_365d_pct"):
                if new_col not in cols:
                    conn.execute(text(f"ALTER TABLE historical_performances ADD COLUMN {new_col} FLOAT"))
            score_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(ipo_scores)")).fetchall()}
            if "horizon_profile" not in score_cols:
                conn.execute(text("ALTER TABLE ipo_scores ADD COLUMN horizon_profile VARCHAR(40) DEFAULT 'LONG_TERM'"))
            rep_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(ai_research_reports)")).fetchall()}
            if "data_version" not in rep_cols:
                conn.execute(text("ALTER TABLE ai_research_reports ADD COLUMN data_version VARCHAR(80)"))
            if "data_fingerprint" not in rep_cols:
                conn.execute(text("ALTER TABLE ai_research_reports ADD COLUMN data_fingerprint VARCHAR(80)"))


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
