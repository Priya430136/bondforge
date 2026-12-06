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

## Running Automated Tests

```bash
cd backend
pip install -e ".[dev]"
pytest
```

## Running Locust Load Tests

```bash
locust -f loadtests/locustfile.py --host http://localhost:8000
```
