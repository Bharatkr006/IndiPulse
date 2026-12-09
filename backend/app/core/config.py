from functools import lru_cache
from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[3]


def sanitize_api_key(raw: str) -> str:
    """Normalizes pasted API keys (strips whitespace, quotes, or accidental KEY= prefix)."""
    val = (raw or "").strip().strip('"').strip("'").strip()
    if val.upper().startswith("GEMINI_API_KEY="):
        val = val.split("=", 1)[1].strip().strip('"').strip("'")
    return val


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "IndiPulse IPO Intelligence"
    ENVIRONMENT: str = "development"
    LOG_LEVEL: str = "INFO"

    # SQLite default; modular so PostgreSQL URL works as drop-in replacement
    DATABASE_URL: str = "sqlite:///backend/storage/ipo_intelligence.db"
    BACKUP_DIR: str = "backend/storage/backups"
    BACKUP_RETENTION_COUNT: int = 10

    ENABLE_SCHEDULER: bool = True
    AUTO_BOOTSTRAP_ON_EMPTY_DB: bool = True

    SINGLE_USER_MODE: bool = True
    JWT_SECRET_KEY: str = "indipulse-dev-8f3c9e2a4b7d1065e19a3c4f7b8d2e5a9c1f0b3d6e8a2c4f"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440

    DEFAULT_ADMIN_EMAIL: str = "analyst@indipulse.local"
    DEFAULT_ADMIN_PASSWORD: str = "ChangeMe123!"

    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"

    DOCUMENT_STORAGE_DIR: str = "backend/storage/prospectuses"
    CORS_ORIGINS: str = "http://127.0.0.1:3000,http://localhost:3000"

    @property
    def resolved_gemini_api_key(self) -> str:
        return sanitize_api_key(self.GEMINI_API_KEY)

    @property
    def resolved_database_url(self) -> str:
        url = self.DATABASE_URL.strip()
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        if url.startswith("sqlite:///") and not url.startswith("sqlite:////"):
            rel_path = url.replace("sqlite:///", "", 1)
            p = Path(rel_path)
            if not p.is_absolute():
                p = BASE_DIR / p
            p.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite:///{p.as_posix()}"
        return url

    @property
    def is_sqlite(self) -> bool:
        return self.resolved_database_url.startswith("sqlite:")

    @property
    def sqlite_file_path(self) -> Path | None:
        if not self.is_sqlite:
            return None
        return Path(self.resolved_database_url.replace("sqlite:///", "", 1))

    @property
    def backup_path(self) -> Path:
        p = Path(self.BACKUP_DIR)
        if not p.is_absolute():
            p = BASE_DIR / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def cors_origin_list(self) -> List[str]:
        return [x.strip() for x in self.CORS_ORIGINS.split(",") if x.strip()]

    @property
    def storage_path(self) -> Path:
        p = Path(self.DOCUMENT_STORAGE_DIR)
        if not p.is_absolute():
            p = BASE_DIR / p
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def get_settings() -> Settings:
    return Settings()
