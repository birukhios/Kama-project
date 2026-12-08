# Project Radar: notes for Claude Code

Satellite + behaviour monitoring for Development Bank of Ethiopia project loans (KAMA 2026). See README.md for the full picture and the production checklist.

## Layout
- `backend/app/` FastAPI app: `api.py` routes, `scoring.py` rules engine, `auth.py` roles, `worker.py` weekly scheduler
- `backend/app/satellite/` Sentinel-2 pipeline: `stac.py` (load), `change.py` (detection, numpy only), `service.py` (periods + run)
- `backend/config/scoring.yaml` scoring rules; change numbers here, not in code
- `backend/data/` seed data: `sites.json` (real public sites, with sources) and `sample_portfolio.json` (invented)
- `web/index.html` single-file web app, served by the API at `/`

## Commands (run from `backend/`)
- Install: `pip install -r requirements-dev.txt`
- Test: `pytest -q`; lint: `ruff check app tests`
- Run: `uvicorn app.main:app --reload` (no keys set = open dev mode)
- One satellite pass: `python -m app.worker --once`
- Full stack: `docker compose up -d --build` from the repo root

## Rules
- Keep every score explainable: each point needs a plain-language reason.
- Real sites in `sites.json` must keep a public source URL and never get an invented credit score or borrower data.
- Sample portfolio data stays marked `is_sample`.
- Never commit `.env` or real DBE data.

## Next tasks
1. Run a live satellite check (`POST /api/projects/r-hawassa/satellite-check`) and fix anything the live catalogue reveals.
2. Verify and correct site coordinates (only Hawassa is exact).
3. Add Alembic migrations.
4. Calibrate change thresholds on sites with known progress; write a model card.
