# Problem 1 - High-Precision Bond Pricing Engine

**Candidate:** Priya  
**Institution & Roll Identifier:** VIT Bhopal | 23BCE10599  
**GitHub Repository:** https://github.com/Priya430136/bondforge (confirm reviewer access)  
**Target Commit Hash:** [REPLACE WITH THE EXACT FROZEN SUBMISSION SHA]

## 1. Problem definition

Bond valuation depends on market yields, cash-flow dates, day-count rules, coupon schedules, and accrued interest. BondForge provides deterministic fixed-rate bond valuation and related risk and demand-response analytics.

## 2. Solution approach and use case

Users submit a bond term sheet and settlement date through the web UI or API. The service validates inputs, constructs remaining cash flows, calculates clean and dirty prices, and returns yield and risk measures. Registered bonds and market snapshots can be reused; optional persistence records a valuation for later replay. A configurable price-elasticity model estimates demand response to price changes.

## 3. User interface

The React application provides bond management, a pricing calculator, batch pricing, analytics, market data, monitoring, and audit replay views. The API also exposes OpenAPI documentation at `/docs`.

## 4. Architecture and technical approach

FastAPI and Pydantic form the HTTP and validation layer. The Python domain engine uses `Decimal` for authoritative bond calculations, explicit day-count and compounding conventions, coupon schedules, and yield solving. SQLAlchemy and Alembic handle persistence. NumPy float64 batch results are checked against Decimal results; mismatches fall back to Decimal. Docker Compose coordinates PostgreSQL, migrations, the API, and the frontend.

## 5. Invariants, concurrency, and edge conditions

The implementation validates finite monetary and rate inputs, positive face and redemption values, date ordering, yield domains, and supported conventions. Batch records are isolated so invalid items need not invalidate valid items. CPU-heavy work is moved off the async event loop. **Verification:** 48 financial, day-count, edge-case, risk, and property tests passed in 10.54 seconds. Full-suite verification is incomplete because SQLite-backed health and repository tests stalled under the available Python 3.13 environment.

## 6. Empirical benchmarks and performance metrics

The one-command sample evaluation built and started the Compose stack, then priced one sample bond in 37.7 seconds on the current Windows Docker Desktop host with cached image layers. Benchmark and Locust harnesses are provided under `backend/benchmarks` and `backend/load_tests`. **Latency percentiles, throughput, hardware details, workload parameters, and baseline comparisons still need to be measured and added before submission.**

## 7. Trade-offs and scalability limits

Decimal arithmetic is used for authoritative accuracy; NumPy offers a faster approximate batch path with parity checking and fallback. Schedule and cash-flow caches are bounded. Performance at 10x throughput has not been measured. Likely pressure points to measure include Decimal root solving, database persistence, and response serialization; these are hypotheses, not benchmark findings.

## 8. AI assistance audit

OpenAI Codex assisted with the current repository review and preparation of the submission documentation and sample-evaluation runner. **Before submission, add every other LLM or AI development utility used during the earlier project work. Also add one verified AI-generated logic error or incorrect assumption, how it was diagnosed, and how it was corrected. No production-code example has been verified in the available project history, so this required audit entry remains incomplete.**
