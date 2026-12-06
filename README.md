# BondForge — High-Precision Bond Pricing and Analytics Engine

Deterministic, auditable fixed-income valuation, cash-flow schedule generation, risk analytics, and configurable Price Elasticity of Demand (PED) engine built for the Yubi Engineering Campus Challenge.

## Stack

- **Backend**: Python 3.12, FastAPI, Pydantic v2, `decimal.Decimal` (28-digit precision), `NumPy` (vectorized batch kernel), SQLAlchemy 2.0 (async), Alembic
- **Database**: PostgreSQL 16 (`NUMERIC` monetary columns, `CHECK` constraints, immutable audit runs)
- **Frontend**: React 19, TypeScript, Tailwind CSS, Recharts
- **Testing**: Pytest, Hypothesis (property-based financial invariants), Locust (load testing)
- **Deployment**: Docker & Docker Compose

The frontend npm package is named `bondforge`; the frontend lockfile is kept in sync
with `package.json`.

## Quick Start (Docker Compose)

```bash
cp .env.example .env
# Set POSTGRES_PASSWORD in .env
docker compose up --build
```

- Frontend UI (default): `http://localhost:3000` (change the port to match `FRONTEND_PORT` in `.env`)
- FastAPI OpenAPI Docs: `http://localhost:8000/docs`

## One-command sample evaluation

With Docker Engine and Docker Compose installed, run this from the repository root:

```bash
python scripts/run_sample_evaluation.py
```

The runner creates a local ignored `.env` with a random PostgreSQL password when one
is not configured, builds and starts the Compose stack, waits for API readiness, and
prices a fixed sample bond without persisting an audit record. It prints the returned
price and risk fields. Startup is bounded to three minutes; whether a cold build
finishes within that limit depends on the machine and its network/cache state. The
services remain running after the sample; stop them with `docker compose down`.

At final review on Windows, the sample run exceeded the 180-second limit during the
frontend image's uncached `npm ci` build step. Existing BondForge containers remained
healthy; a newly built frontend plus API sample was not verified within three minutes
on that run. The same sample request sent directly to the already-running API did
price successfully (clean 1010.80136206, dirty 1042.08589244); this does not validate
cold startup time.

## Architecture and execution flow

The React application calls the FastAPI `/api/v1` routes through the Vite development
proxy or the production Nginx reverse proxy. FastAPI validates each request with
Pydantic schemas, resolves inline or database-backed bonds and market snapshots, then
passes domain inputs to the Python pricing service. The domain layer creates coupon
schedules and cash flows and performs Decimal valuation and risk calculations. Batch
requests can use a NumPy float64 path, which is compared with Decimal results and falls
back to Decimal when parity tolerances are exceeded. SQLAlchemy repositories persist
registered bonds, market data, and optional valuation audit runs; Alembic migrations
are run before the API starts in Compose. The API returns typed results to the React
pages for pricing, analytics, market data, and audit replay.

Backend tests are kept under `backend/tests`; see [tests/README.md](./tests/README.md)
for the test suite entry point.

Docker uses lockfile-based frontend and backend installs. A one-shot migration service waits
for PostgreSQL health and must finish successfully before FastAPI starts; frontend routing
waits for the backend readiness check. Host ports bind to loopback by default.
The application dependencies are locked, but Docker base images use mutable version tags
rather than immutable digests, so a later image rebuild may pick up upstream patch changes.

## Running Locally with Separate Processes

FastAPI is the only backend and owns every bond, risk, curve, and batch calculation.
The React/Vite frontend only calls `/api/v1` routes.

Terminal 1 - start PostgreSQL and FastAPI:

```bash
cd backend
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
pip install --require-hashes -r requirements-dev.lock

# Set DATABASE_URL and other settings in backend/.env or the shell
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Terminal 2 - start the React frontend:

```bash
npm ci
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api/*` to `http://localhost:8000`
by default. To use another FastAPI host, set:

```bash
VITE_API_PROXY_TARGET=http://127.0.0.1:8000
```

## Running Automated Tests

```bash
cd backend
pip install --require-hashes -r requirements-dev.lock
python -m pytest -o addopts="" -v
```

## Verification and measured benchmarks

The final backend suite ran on Python 3.12.6 on Windows: 111 passed, 0 failed, 0
skipped (20.34 seconds). Frontend `npm ci`, `npm run lint`, and `npm run build` also
passed. The one-command sample evaluation was attempted; the uncached frontend Docker
dependency-install step exceeded its 180-second deadline. Full bond pricing references
and earlier Compose workflow results are in
[FINANCIAL_VALIDATION_REPORT.md](./FINANCIAL_VALIDATION_REPORT.md).

`backend/benchmarks/benchmark_engine.py` measured 500 warmed single-bond valuations:
mean 1.3976 ms, p50 0.9042 ms, p95 3.8630 ms, p99 6.7785 ms, 715 valuations/s.
Its synthetic batch measurements were:

| Batch size | Decimal total / throughput | NumPy total / throughput | Peak traced heap (Decimal / NumPy) |
| ---: | ---: | ---: | ---: |
| 100 | 511.85 ms / 195.4 per s | 25.71 ms / 3,890.0 per s | 3.03 / 0.82 MiB |
| 1,000 | 4,986.90 ms / 200.5 per s | 194.06 ms / 5,153.1 per s | 23.32 / 7.39 MiB |
| 10,000 | 50,660.51 ms / 197.4 per s | 1,309.03 ms / 7,639.2 per s | 200.23 / 9.54 MiB |

These are one synthetic in-process run, not a production service SLA or a statistically
repeated benchmark. The database microbenchmarks use in-memory SQLite, not PostgreSQL;
for example, filtered bond listing averaged 3.565 ms over 50 iterations and persisting
50 runs with 20 cash flows each averaged 5.388 ms per run. In a separate real Compose
UI smoke run, one registered bond valuation reported 2.50 ms engine compute time and
a one-item exact batch reported 11.61 ms. Workload, hardware, caching, and container
limits affect all measurements; no external baseline was tested. A final Windows
benchmark rerun was interrupted after about four minutes without results, so these
figures remain the values from the recorded Linux run.

### Backend environment variables

The backend requires `DATABASE_URL`; there is no default database or credential fallback.
Use a URL with an explicit PostgreSQL username and password, for example:
`postgresql+asyncpg://bondforge_user:YOUR_PASSWORD@localhost:5432/bondforge`.
For Docker Compose, set `POSTGRES_PASSWORD` in the root `.env`; Compose builds the
backend URL from the PostgreSQL settings. Never commit real credentials.
Compose runs Alembic in a one-shot `migrate` service after PostgreSQL is healthy and
starts FastAPI only after migration completion. The database, API, and frontend host
ports bind to loopback by default; override `POSTGRES_PORT`, `API_PORT`, or
`FRONTEND_PORT` in `.env` if those local ports are occupied.

Copy [backend/.env.example](./backend/.env.example) for local backend configuration.
It documents the runtime variables and their defaults:

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Required async PostgreSQL connection URL. SQLite+aiosqlite is accepted for isolated tests only. |
| `BONDFORGE_ENV`, `BONDFORGE_LOG_LEVEL`, `BONDFORGE_ENGINE_VERSION` | Runtime environment, logging threshold, and engine version. |
| `BONDFORGE_API_V1_PREFIX`, `BONDFORGE_CORS_ORIGINS` | API URL prefix and comma-separated frontend origins. |
| `BONDFORGE_DEFAULT_PAGE_LIMIT`, `BONDFORGE_MAX_PAGE_LIMIT` | Default and maximum API page sizes. |
| `BONDFORGE_MAX_BATCH_SIZE`, `BONDFORGE_BATCH_CHUNK_SIZE` | Batch request and processing chunk limits. |
| `BONDFORGE_DB_POOL_SIZE`, `BONDFORGE_DB_MAX_OVERFLOW`, `BONDFORGE_DB_POOL_TIMEOUT`, `BONDFORGE_DB_ECHO` | SQLAlchemy connection-pool and SQL logging controls. |

For Docker Compose, the root `.env.example` also lists `POSTGRES_DB`,
`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_PORT`, `API_PORT`, `FRONTEND_PORT`,
`BONDFORGE_ENV`, `BONDFORGE_LOG_LEVEL`, `BONDFORGE_CORS_ORIGINS`,
`BONDFORGE_MAX_BATCH_SIZE`, and `VITE_API_PROXY_TARGET`. Replace placeholder
credentials before starting services.

## Running Locust Load Tests

```bash
cd backend
pip install --require-hashes -r requirements-dev.lock
locust -f load_tests/locustfile.py --host http://localhost:8000
```
