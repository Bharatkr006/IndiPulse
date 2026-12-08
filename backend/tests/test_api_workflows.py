import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from app.core.database import SessionLocal, init_db
from app.main import app
from app.models import Company, IPO


def _ensure_sample_ipo():
    init_db()
    db = SessionLocal()
    try:
        if db.query(IPO).count() == 0:
            c = Company(name="Test Sync Corp", normalized_name="test sync corp", sector="Technology")
            db.add(c)
            db.flush()
            db.add(
                IPO(
                    company_id=c.id,
                    slug="test-sync-corp",
                    company_name="Test Sync Corp",
                    symbol_nse="TESTSYNC",
                    board_type="MAINBOARD",
                    status="OPEN",
                    price_band_low=100.0,
                    price_band_high=110.0,
                    primary_source="TEST",
                )
            )
            db.commit()
    finally:
        db.close()


def test_api_health_zero_login_workspace_and_backups():
    _ensure_sample_ipo()
    with TestClient(app) as client:
        r_health = client.get("/health")
        assert r_health.status_code == 200
        assert r_health.json()["database"] == "sqlite"
        assert r_health.json()["scheduler"]["running"] is True

        r_dash = client.get("/api/v1/dashboard/overview")
        assert r_dash.status_code == 200
        assert "source_health" in r_dash.json()

        r_phealth = client.get("/api/v1/pipeline/health")
        assert r_phealth.status_code == 200
        assert r_phealth.json()["scheduler"]["running"] is True

        r_bkp = client.post("/api/v1/pipeline/backup")
        assert r_bkp.status_code == 200
        assert r_bkp.json()["status"] == "SUCCESS"

        r_ipos = client.get("/api/v1/ipos?limit=5")
        assert r_ipos.status_code == 200
        first_id = r_ipos.json()["items"][0]["id"]

        # Zero-login single-user mode works directly for Settings & Watchlist
        r_set = client.get("/api/v1/settings")
        assert r_set.status_code == 200
        assert "DISABLED" in r_set.json()["gmp_policy"]

        r_add = client.post("/api/v1/watchlist", json={"ipo_id": first_id})
        assert r_add.status_code == 200
        r_wl = client.get("/api/v1/watchlist")
        assert any(w["ipo"]["id"] == first_id for w in r_wl.json()["items"])
        r_del = client.delete(f"/api/v1/watchlist/{first_id}")
        assert r_del.status_code == 200

        # JWT login endpoint also works cleanly
        r_login = client.post(
            "/api/v1/auth/login",
            json={"email": "analyst@indipulse.local", "password": "ChangeMe123!"},
        )
        assert r_login.status_code == 200
