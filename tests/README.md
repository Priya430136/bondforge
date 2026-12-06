# Test suite entry point

The Python test suite lives in `backend/tests` alongside the FastAPI application.
From the repository root, install the locked backend development dependencies and
run it with:

```bash
python -m pip install --require-hashes -r backend/requirements-dev.lock
python -m pytest backend/tests
```

The suite contains unit, integration, migration, and property-based tests. This file
is an index only; it does not replace those tests.
