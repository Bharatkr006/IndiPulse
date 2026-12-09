# IndiPulse — Self-Operating Indian IPO Intelligence Platform

An automated, light-mode Indian IPO research platform built with **Next.js + TypeScript + Tailwind CSS + Recharts** and **Python + FastAPI + SQLite (modular SQLAlchemy) + APScheduler + Google Gemini + scikit-learn**.

## Zero-Config Automation Architecture

- **Database:** Uses **SQLite** by default (`backend/storage/ipo_intelligence.db`) with WAL mode, automatic table creation on startup, and automated online SQLite backups (`backend/storage/backups/`). Modular SQLAlchemy configuration allows switching `DATABASE_URL` to PostgreSQL later without changing application code.
- **Scheduler:** Uses **APScheduler** in-process (zero Redis or Celery required). Automatically discovers NSE/BSE/SEBI IPOs every 20 minutes, updates historical listing outcomes & retrains/backtests every 6 hours, and backs up the database every 12 hours.
- **Self-Bootstrap:** On first launch with an empty database, automatically discovers active/upcoming/historical IPOs, computes scores, trains the chronological ML model, and runs backtesting in the background.
- **Only Optional Manual Input:** Your `GEMINI_API_KEY` (configured in `.env` or via the **Settings** UI). Without it, the platform runs deterministically using PyMuPDF, pdfplumber, RapidOCR, Python financial calculations, and the statistical model.

## Core Capabilities

1. **Automated Official IPO Discovery (`NSE`, `BSE`, `SEBI`)**
   - Discovers Mainboard & SME IPOs across Upcoming, Open, Closed, Recently Listed, and Withdrawn states.
   - Tracks official QIB, NII, bNII, sNII, Retail, and Employee subscription data.
   - **Strict No-GMP Policy:** Complies with SEBI's November 23, 2026 advisory — unofficial Grey Market Premium (GMP) is never scraped, displayed, or used.

2. **Prospectus Download & Extraction**
   - Automatically locates & downloads DRHP, RHP, Final Prospectus, and NSE Ratios/Basis PDFs.
   - Extracts page-cited text/tables via **PyMuPDF**, **pdfplumber**, and **RapidOCR** fallback.
   - Normalizes units (`₹`, `Lakh`, `Million`, `Crore`) and distinguishes Consolidated vs Standalone statements.

3. **Financial, Valuation, Scoring & Allotment Engines**
   - Python-validated ratios (YoY/3Y CAGR, EBITDA/PAT margins, ROE, ROCE, D/E, OCF/PAT) + red-flag detection (Other Income spikes, negative OCF vs positive PAT).
   - Same-sector NSE peer valuation comparison (`Attractive`, `Fairly Valued`, `Expensive`, `Highly Overvalued`).
   - Transparent 100-pt rubric (`25/20/15/10/15/15`), Mainboard vs SME risk separation, Governance Risk Override, and Allotment & Expected Return modeling.

4. **Chronological Listing Predictor & Backtester**
   - Trains a zero-leakage Gradient Boosted model on verified NSE + Yahoo Finance historical IPOs (`P(>0%)`, `P(>=5%)`, `P(>=10%)`, `P(<0%)`, Bear/Base/Bull scenarios) and refuses unvalidated estimates with `"Prediction unavailable — insufficient validated data."`

## Quick Start

```powershell
# 1. Optional: copy .env.example to .env and add GEMINI_API_KEY (or set it in Settings UI)
# 2. Start locally (zero Postgres or Redis required)
.\scripts\start-local.ps1
```

Or with Docker:
```bash
docker compose up --build
```

- Dashboard: `http://127.0.0.1:3000`
- Backend API Docs: `http://127.0.0.1:8000/docs`

## Simple Vercel Deployment

1. **Frontend (Vercel):**
   - Import this repository (`Bharatkr006/IndiPulse`) in Vercel.
   - Set **Root Directory** to `frontend`.
   - Set Environment Variable: `NEXT_PUBLIC_API_BASE_URL=https://<your-backend-host>/api/v1`.
   - Click **Deploy** (Next.js 16 builds automatically via `npm run build`).
2. **Backend API (1-Click Render Blueprint):**
   - On [Render](https://render.com), click **New +** → **Blueprint** → select `Bharatkr006/IndiPulse`.
   - Render auto-loads `render.yaml` — just paste your `GEMINI_API_KEY` and click **Deploy**.
   - Copy the generated Render URL (e.g. `https://indipulse-api.onrender.com`) + `/api/v1` into Vercel's `NEXT_PUBLIC_API_BASE_URL`.

## Running Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

> **Disclaimer:** This platform is a research and decision-support system only. It does not guarantee IPO allotment or profitable returns and does not constitute investment advice.
