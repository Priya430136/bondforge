# BondForge — High-Precision Bond Pricing and Analytics Engine

Deterministic, auditable fixed-income valuation, cash-flow schedule generation, risk analytics, and configurable Price Elasticity of Demand (PED) engine built for the Yubi Engineering Campus Challenge.

## Stack

- **Backend**: Python 3.12, FastAPI, Pydantic v2, `decimal.Decimal` (28-digit precision), `NumPy` (vectorized batch kernel), SQLAlchemy 2.0 (async), Alembic
- **Database**: PostgreSQL 16 (`NUMERIC` monetary columns, `CHECK` constraints, immutable audit runs)
- **Frontend**: React 19, TypeScript, Tailwind CSS, Recharts
- **Testing**: Pytest, Hypothesis (property-based financial invariants), Locust (load testing)
- **Deployment**: Docker & Docker Compose

## Quick Start (Docker Compose)

```bash
cp .env.example .env
# Set POSTGRES_PASSWORD in .env
docker compose up --build
```

- Frontend UI: `http://localhost:3000`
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
pytest
```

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
