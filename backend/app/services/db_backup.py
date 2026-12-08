from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from app.core.config import get_settings
from app.core.logging import logger


def create_database_backup() -> Dict[str, Any]:
    """Creates an online consistent backup of the SQLite database and prunes old snapshots."""
    settings = get_settings()
    if not settings.is_sqlite:
        return {
            "status": "SKIPPED",
            "reason": "Automated online file backup applies to SQLite; use pg_dump for external PostgreSQL.",
        }

    src_path = settings.sqlite_file_path
    if not src_path or not src_path.exists():
        return {"status": "SKIPPED", "reason": "SQLite database file not created yet."}

    backup_dir = settings.backup_path
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dest_path = backup_dir / f"ipo_intelligence_{ts}.db"

    try:
        with sqlite3.connect(str(src_path), timeout=30) as src_conn:
            with sqlite3.connect(str(dest_path)) as dst_conn:
                src_conn.backup(dst_conn)

        # Prune oldest backups beyond retention limit
        backups = sorted(backup_dir.glob("ipo_intelligence_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in backups[settings.BACKUP_RETENTION_COUNT :]:
            try:
                old.unlink()
            except OSError:
                pass

        logger.info(f"Created SQLite backup: {dest_path.name} ({dest_path.stat().st_size} bytes)")
        return {
            "status": "SUCCESS",
            "backup_file": dest_path.name,
            "size_bytes": dest_path.stat().st_size,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as exc:
        logger.warning(f"Database backup failed: {exc}")
        return {"status": "FAILED", "error": str(exc)}


def list_database_backups() -> List[Dict[str, Any]]:
    settings = get_settings()
    backup_dir = settings.backup_path
    backups = sorted(backup_dir.glob("ipo_intelligence_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [
        {
            "filename": b.name,
            "size_kb": round(b.stat().st_size / 1024.0, 1),
            "created_at": datetime.fromtimestamp(b.stat().st_mtime, tz=timezone.utc).isoformat(),
        }
        for b in backups
    ]
