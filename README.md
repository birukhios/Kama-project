# Project Radar and Mekina Value

**Mekina Value** (`backend/app/valuation/`, demo at `/mekina/`) answers DBE challenge 3: what is a financed machine worth over the life of a lease? It combines a double square root depreciation curve per machine family, a LightGBM correction for origin, condition, region and source, and MAPIE conformal prediction ranges (90% coverage on unseen data). `POST /api/valuation` returns the month-by-month value in birr and US dollars against the loan balance, with exchange-rate and market-shock scenarios, and the extra collateral needed. It trains on synthetic data until `backend/data/ethiopia_prices.csv` exists; `load_bluebook()` reads the Kaggle Blue Book for Bulldozers file for testing on real auctions.


Satellite and behaviour monitoring for development-bank project loans. Built for the KAMA 2026 open-innovation programme (Development Bank of Ethiopia challenge). Every component is open source.

Project Radar watches each funded project from three angles and turns them into one explainable traffic-light score:

1. **Satellite progress.** Sentinel-2 images, compared with the same season a year earlier, and checked against a ring of land around the site so that rain and season are not mistaken for construction.
2. **Borrower behaviour.** Repayment delays, late reports, extra-money requests and missed contacts.
3. **Region and sector stress.** Security, price shocks and foreign-currency exposure.

A person always makes the final decision. Every score shows its reasons, and every action is written to an audit log.

## Architecture

```
 Web app (web/index.html) ──► FastAPI (backend/app) ──► PostgreSQL / PostGIS
                                  │        ▲
                                  │        └── Worker (APScheduler, weekly)
                                  ▼                 │
                         Scoring rules (YAML)       ▼
                                              STAC catalogue ──► Sentinel-2 L2A (free, public)
```

| Part | Open-source tool | Where |
|---|---|---|
| API | FastAPI, Uvicorn, Pydantic | `backend/app/api.py` |
| Database | PostgreSQL 16 + PostGIS (SQLite for laptops and tests), SQLAlchemy 2 | `backend/app/models.py` |
| Satellite search and loading | pystac-client, odc-stac, rasterio | `backend/app/satellite/stac.py` |
| Change detection | NumPy: NDVI / NDBI / BSI, difference-in-differences with a control ring, 3×3 majority filter | `backend/app/satellite/change.py` |
| Image upload analyser | scikit-learn k-means, Pillow | `backend/app/analyser.py` |
| Scoring | Rules + points scorecard, configured in YAML | `backend/config/scoring.yaml`, `backend/app/scoring.py` |
| Scheduling | APScheduler | `backend/app/worker.py` |
| Sign-in | API keys with roles; OpenID Connect via Keycloak (optional) | `backend/app/auth.py` |
| Monitoring | Prometheus metrics at `/metrics`, JSON logs | `backend/app/main.py` |
| Packaging and CI | Docker, Docker Compose, GitHub Actions, ruff, pytest | repo root |

## How the satellite check works

For each project, the worker:

1. Loads every Sentinel-2 L2A scene with under 30% cloud for the **last 90 days**, and for the **same 90 days a year earlier**.
2. Masks clouds and shadows with the scene classification layer (SCL), then takes a median composite.
3. Computes NDVI (vegetation), NDBI (built-up) and BSI (bare soil and earthworks).
4. Compares the **site** (300 m radius) with a **control ring** (600 to 1500 m). Change that also happened in the ring is subtracted out.
5. Counts a pixel as changed only when its adjusted NDBI or BSI moved by more than max(0.05, 3 × the ring's MAD), and most of its neighbours did too.
6. Returns `progress`, `none`, `unclear` or `no-data`, with all metrics saved.

The tests prove the two cases that matter: a whole area greening in the rainy season gives `none`, and about 1 hectare of new roofs gives `progress`, even during a season change.

## Run it

**On a laptop (no Docker):**

```bash
cd backend
pip install -r requirements-dev.txt
pytest -q                          # 29 tests
uvicorn app.main:app --reload      # http://localhost:8000
```

With no keys configured it runs in open development mode and logs a warning.

**On a server:**

```bash
cp .env.example .env               # set a database password and real API keys
docker compose up -d --build       # db + api + weekly worker
docker compose --profile sso up -d # optional: Keycloak for staff single sign-on
```

Put a TLS reverse proxy (Caddy or nginx) in front of port 8000.

## API

All routes are under `/api`. Send `X-API-Key: <key>` or `Authorization: Bearer <OIDC token>`.

| Method | Path | Role | What it does |
|---|---|---|---|
| GET | `/health` | none | Liveness check |
| GET | `/projects?kind=loan\|site` | viewer | Projects with score or status |
| GET | `/projects/{id}` | viewer | Detail with notes, checks and verdicts |
| POST | `/projects` | admin | Add a project |
| PATCH | `/projects/{id}` | officer | Update behaviour, context, progress or location |
| POST | `/projects/{id}/verdict` | officer | Officer's imagery verdict: progress, none or unclear |
| POST | `/projects/{id}/notes` | officer | Add a field note |
| POST | `/projects/{id}/satellite-check` | officer | Run the Sentinel-2 check now |
| POST | `/projects/{id}/analyse-upload` | officer | Compare two uploaded images (k-means) |
| GET | `/scoring-rules` | viewer | The active scoring rules |
| GET | `/audit` | admin | Audit log |

Interactive docs are at `/docs`.

## Data

- `backend/data/sites.json`: 14 real public project sites (industrial parks and sugar projects). Each has its status from a linked public source. They are **not** presented as DBE borrowers and get no credit score. Coordinates are approximate except Hawassa; confirm them before relying on the satellite check.
- `backend/data/sample_portfolio.json`: an **invented** loan portfolio for demonstration. Replace it with DBE data through the API during the pilot.

## Production readiness

Done:
- [x] Role-based access (viewer / officer / admin) with API keys or OpenID Connect
- [x] Audit log of every verdict, note, check and change
- [x] Input validation, upload size limits, security headers, non-root container
- [x] Explainable, versioned scoring rules kept outside the code
- [x] Satellite checks that resist seasonal change, with cloud masking and a no-data state
- [x] Scheduled worker that keeps going when one site fails
- [x] Health check, Prometheus metrics, structured logs
- [x] Tests, lint, Docker build in CI

Before going live at DBE:
- [ ] Run the satellite check against the live catalogue from a server with internet access. It is unit-tested on synthetic scenes only, because the build environment could not reach the catalogue.
- [ ] Calibrate the change thresholds on 20 to 50 DBE sites where real progress is known, and record the results in a model card.
- [ ] Add Alembic migrations once the schema is agreed (the tables are currently created on start-up).
- [ ] Replace sample data with DBE loan records, and get exact site locations or boundaries.
- [ ] Deploy on DBE premises behind TLS; nightly database backups; Grafana dashboards for the Prometheus metrics.
- [ ] Data-protection review under Proclamation 1321/2024; penetration test.
- [ ] Later: Sentinel-1 radar for the rainy season, and a trained model for new buildings (for example TorchGeo, or a geospatial foundation model such as Clay or Prithvi).
