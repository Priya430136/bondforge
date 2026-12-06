# Problem 1 - High-Precision Bond Pricing Engine

**Candidate:** Priya<br>
**Institution & Roll Identifier:** VIT Bhopal | 23BCE10599<br>
**GitHub Repository:** https://github.com/Priya430136/bondforge<br>
**Target Commit Hash:** Supplied separately with the submission. A Git commit cannot contain its own SHA because changing the file to add that SHA changes the commit SHA.

## 1. Problem definition

Bond valuation depends on market yields, dated cash flows, settlement, coupon schedules, accrued interest, day-count rules, and compounding. BondForge provides deterministic fixed-rate bond valuation and related yield, risk, batch, audit replay, market-data, and demand-elasticity analytics.

## 2. Solution approach and use case

Users register a bond or submit an ad-hoc term sheet through the React interface or API, choose settlement and market inputs, and receive clean and dirty prices, accrued interest, discounted cash flows, yield, and risk measures. Batch requests validate and isolate each item. Optional audit persistence records inputs and outputs for deterministic replay.

## 3. User interface

The React application provides bond management, pricing, batch pricing, analytics, market data, monitoring, and audit replay views. FastAPI provides the `/api/v1` interface and OpenAPI documentation at `/docs`.

## 4. System architecture and technical approach

FastAPI and Pydantic handle HTTP validation. The Python domain engine uses 28-digit `Decimal` arithmetic, explicit coupon schedules, day-count and compounding conventions, discounted cash flows, and safeguarded yield solving. SQLAlchemy and Alembic persist PostgreSQL records. The NumPy batch kernel offers a faster float64 path; application batch valuation checks parity and falls back to Decimal when needed. Docker Compose orders PostgreSQL health, migrations, FastAPI readiness, and frontend startup.

## 5. Invariants, concurrency, and edge conditions

The suite covers price/yield monotonicity, discounted-cash-flow sums, clean/dirty price relationships, YTM round trips, deterministic output, batch parity, invalid inputs, day counts, stubs, leap years, negative yields, and extreme solver targets. Python 3.12.16 run: **103 passed, 0 failed, 0 skipped** in 13.43 seconds. A live Compose UI run also registered and priced a bond, executed a batch, returned analytics, and replayed a persisted audit run as an exact match. Full numerical examples and limitations are in `FINANCIAL_VALIDATION_REPORT.md`.

## 6. Empirical benchmarks and performance metrics

Measured with `backend/benchmarks/benchmark_engine.py` on Python 3.12.16, Linux 6.6 WSL2, x86_64, 12 CPUs and 7.61 GiB reported to the container (NumPy 2.2.1). The 500 warmed single-bond sample measured mean 1.3976 ms, p50 0.9042 ms, p95 3.8630 ms, p99 6.7785 ms, and 715.0 valuations/s.

| Synthetic batch | Exact Decimal | Vectorized NumPy |
|---:|---:|---:|
| 100 | 511.85 ms; 195.4 bonds/s; 3.03 MiB peak traced heap | 25.71 ms; 3,890.0 bonds/s; 0.82 MiB |
| 1,000 | 4,986.90 ms; 200.5 bonds/s; 23.32 MiB | 194.06 ms; 5,153.1 bonds/s; 7.39 MiB |
| 10,000 | 50,660.51 ms; 197.4 bonds/s; 200.23 MiB | 1,309.03 ms; 7,639.2 bonds/s; 9.54 MiB |

This was one synthetic in-process run, not a repeated statistical benchmark or production SLA. Database microbenchmarks used in-memory SQLite, not PostgreSQL: filtered listing averaged 3.565 ms over 50 calls; persistence averaged 5.388 ms per run for 50 runs with 20 cash flows each. A separate one-bond Compose UI pricing smoke run reported 2.50 ms engine compute time; a one-item batch reported 11.61 ms. No external baseline was tested.

## 7. Trade-offs and scalability limits

Decimal is the authoritative calculation path; the vectorized path trades numeric representation for throughput and is guarded by parity checks in application batch processing. The harness shows materially different throughput at 10,000 synthetic valuations, while its SQLite measurements do not characterize PostgreSQL. Production capacity, 10x service throughput, and sustained concurrent workloads remain unmeasured; no service-level latency guarantee is claimed.

## 8. AI assistance audit

OpenAI Codex (GPT-6) was used in this documented review session to inspect the repository, run tests and benchmarks, prepare this report, and correct the frontend sensitivity percentage display. Other AI tools that may have been used during earlier project construction are not recorded in the available project history; this report does not invent them or attribute existing code to them.

One verified AI-generated documentation defect from this session: Codex initially drafted the financial report with Unicode punctuation and formula symbols. In the Windows PowerShell inspection, those characters appeared as mojibake. The diagnosis was a text-decoding/display mismatch; the report was changed to ASCII punctuation and formulas and re-read. This affected documentation display, not financial calculations. Separately, Codex found that the sensitivity UI formatted a backend percentage value as a fractional rate, scaling the displayed percentage by 100. Source inspection confirmed the backend already multiplies the relative price move by 100; the UI was corrected to format that value as a number followed by `%`, then verified in the rebuilt live UI. The original author/tool for that pre-existing bug is unknown, so it is not attributed to AI.
