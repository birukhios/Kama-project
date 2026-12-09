# Project Radar: notes for Claude Code

Two products for the Development Bank of Ethiopia (KAMA 2026). KAMA allows ONE application, so only one is submitted:
- **Project Radar** (DBE challenge 1, early warning): satellite + behaviour monitoring of project loans.
- **Mekina Value** (DBE challenge 3, current lead): machine valuation for lease finance; `backend/app/valuation/`, demo at `web/mekina/`. See README.md for the full picture and the production checklist.

## Layout
- `backend/app/` FastAPI app: `api.py` routes, `scoring.py` rules engine, `auth.py` roles, `worker.py` weekly scheduler
- `backend/app/satellite/` Sentinel-2 pipeline: `stac.py` (load), `change.py` (detection, numpy only), `service.py` (periods + run)
- `backend/config/scoring.yaml` scoring rules; change numbers here, not in code
- `backend/data/` seed data: `sites.json` (real public sites, with sources) and `sample_portfolio.json` (invented)
- `web/index.html` Project Radar web app at `/`; `web/mekina/index.html` Mekina Value demo at `/mekina/`
- `backend/app/valuation/model.py` depreciation curve + LightGBM + MAPIE conformal ranges; `POST /api/valuation`
- `backend/data/ethiopia_prices_template.csv` columns for hand-collected Ethiopian prices; save real ones as `ethiopia_prices.csv`

## Commands (run from `backend/`)
- Install: `pip install -r requirements-dev.txt`
- Test: `pytest -q`; lint: `ruff check app tests`
- Run: `uvicorn app.main:app --reload` (no keys set = open dev mode)
- One satellite pass: `python -m app.worker --once`
- Full stack: `docker compose up -d --build` from the repo root

## Rules
- Keep every score explainable: each point needs a plain-language reason.
- Real sites in `sites.json` must keep a public source URL and never get an invented credit score or borrower data.
- Sample portfolio data stays marked `is_sample`. Synthetic valuation data must never be presented as real Ethiopian prices.
- Never commit `.env` or real DBE data.

## Next tasks (Mekina Value first)
1. Download Kaggle Blue Book for Bulldozers Train.csv locally (not committed) and run `Valuer().fit(load_bluebook(path))` to prove the method on real auction data; report the error and coverage.
2. Collect 200 to 300 Ethiopian machine prices into `data/ethiopia_prices.csv`; check each site's terms before scraping.
3. Wire the Mekina demo page to `POST /api/valuation` (it uses built-in sample curves today).
4. Read NBE directive MCR/02/2020 and align the valuation output with it.

## Project Radar tasks
1. Run a live satellite check (`POST /api/projects/r-hawassa/satellite-check`) and fix anything the live catalogue reveals.
2. Verify and correct site coordinates (only Hawassa is exact).
3. Add Alembic migrations.
4. Calibrate change thresholds on sites with known progress; write a model card.
