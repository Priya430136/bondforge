# BondForge Financial Validation Report

**Scope:** Independent numerical checks and the current backend test suite. This report records observed outputs; it is not a proof of correctness for every convention, instrument, or input.

## Environment and automated tests

- Python used for the validation run: **3.12.16**, in `python:3.12-slim` Docker.
- Development dependencies: installed from `backend/requirements-dev.lock` with pip hash checking (`--require-hashes`). `pip check` reported **No broken requirements found**.
- The first locked install exposed an unmarked Windows-only `pywin32==312` entry that prevented installation on Linux. The entry in `backend/requirements-dev.lock` now has the marker `; sys_platform == "win32"`; the existing hashes remain. The locked install then succeeded in the Linux Python 3.12 container.
- Test command semantics: `python -m pytest -o addopts="" -v`. The Windows-to-container shell transport did not pass the `-o` argument correctly, so the suite was invoked through `pytest.main()` inside the same Python 3.12 container with equivalent arguments `-o addopts= -v`.
- **103 collected; 103 passed; 0 failed; 0 skipped** (11.81 seconds). There were no failure messages because no tests failed.

## Independent bond price checks

The references below were evaluated independently using the present-value formula in Python `Decimal` arithmetic at 50-digit precision, then compared to BondForge's API output. Test tolerance: **1e-7 currency units**. BondForge reports prices rounded to 8 decimal places. All examples use face value 1,000, annual coupons where applicable, coupon-date settlement, and annual compounding. For coupon bonds the coupon dates span four years from settlement; for the zero coupon the maturity is ten years from settlement. The API calls were valuation requests and did not persist data.

| Example | Inputs | Independent formula / expected | BondForge result | Difference (BondForge - reference) | Result |
|---|---|---:|---:|---:|---|
| 1 - Par | Face 1,000; coupon 8%; annual; 4 years; yield 8% | `sum(80/(1.08)^t, t=1..4) + 1000/(1.08)^4` = **1,000.000000000000000000** | **1,000.00000000** | 0 | PASS |
| 2 - Discount | Face 1,000; coupon 8%; annual; 4 years; yield 10% | `sum(80/(1.10)^t, t=1..4) + 1000/(1.10)^4` = **936.602691073014138379** | **936.60269107** | **-0.000000003014138379** | PASS |
| 3 - Premium | Face 1,000; coupon 8%; annual; 4 years; yield 6% | `sum(80/(1.06)^t, t=1..4) + 1000/(1.06)^4` = **1,069.302112253993134258** | **1,069.30211225** | **-0.000000003993134258** | PASS |
| 4 - Zero coupon | Face 1,000; 10 years; yield 5.5%; annual compounding | `1000/(1.055)^10` = **585.430579427606894103** | **585.43057943** | **+0.000000002393105897** | PASS |

## Financial invariants and repeatability

| Check | Observed evidence | Result |
|---|---|---|
| Higher yields lower conventional fixed-rate prices | Four-year, annual 8% coupon: yield 6% -> 1,069.30211225; 8% -> 1,000.00000000; 10% -> 936.60269107. | PASS |
| Dirty = clean + accrued interest | API responses satisfied the identity within 1e-7 for the coupon-date examples. Accrued interest is zero on those settlements. The automated property suite also covers the clean/dirty identity. An independent nonzero-accrual API comparison was not part of this run. | PASS on tested coupon dates; nonzero-accrual independent check unverified |
| Price equals discounted cash-flow sum | Independently calculated PVs agree within 1e-7. BondForge's returned cash-flow PV sum agreed with its returned dirty price within 1e-7 in these examples. | PASS |
| YTM reproduces input price | Round-trip cases listed below reproduced their originating prices/yields within 1e-7, with solver residuals returned by the API. | PASS on listed cases |
| Identical inputs are deterministic | Repeated 8% case returned bit-identical clean price, dirty price, accrued interest, YTM, risk values, and cash-flow output. | PASS |
| Batch vs individual | Both `EXACT_DECIMAL` and vectorized batch modes matched individual clean, dirty, and accrued-interest outputs exactly for 8% and 10% yields (difference 0.00000000). Vectorized response reported 2 compared and 0 fallbacks. | PASS on tested batch |

## YTM solver checks

Annual 8% coupon, four-year bonds were priced then sent back to the YTM solver. Zero-coupon used a ten-year annual maturity. Amounts are per 1,000 face. Price outputs are rounded by the pricing API.

| Case | Price used | Starting/expected yield | BondForge solved yield | Solver / residual | Result |
|---|---:|---:|---:|---|---|
| Par coupon bond | 1,000.00000000 | 8% | 8.00000000% | `SAFEGUARDED_NEWTON`; residual 0 | PASS |
| Discount coupon bond | 936.60269107 | 10% | 10.00000000% | `NEWTON_BRENT_HYBRID`; residual 0 | PASS |
| Premium coupon bond | 1,069.30211225 | 6% | 6.00000000% | `SAFEGUARDED_NEWTON`; residual 0 | PASS |
| Negative yield coupon bond | 1,041.05122344 | -1% | -1.00000000% | API reported no error; residual checked in round trip | PASS |
| Very low price | 325.92592590 | 50% | 50.00000000% | `BRACKET_EXACT` | PASS |
| Very high price | 3,851.85185185 | -25% | -25.00000000% | `NEWTON_BRENT_HYBRID`; residual approximately 7e-14 | PASS |
| Zero coupon | 585.43057943 | 5.5% | 5.50000000% | Residual approximately 4.311e−11 | PASS |

The negative-yield, very-low-price, and very-high-price checks were exercised through the API. Values above are the request/result values recorded in the validation run; they are not a claim that every negative-yield/price domain is supported.

## Limits and conclusion

- The automated test suite and the independent examples passed at the stated tolerances. This supports the tested annual-compounding cases and listed invariants; it does **not** establish correctness for every supported day-count convention, irregular stub, ex-dividend rule, curve, market-data state, or extreme input.
- The coupon-date direct checks have zero accrued interest. A separate independent non-coupon-date calculation with nonzero accrued interest remains unverified here, despite existing automated tests covering accrued-interest cases.
- No engine defect was established by these checks, so no financial-engine code was changed. The only codebase change made during validation was the platform marker on the Windows-only lock entry so the development lock installs reproducibly on Linux.
- Results were obtained against the running BondForge API in this workspace. API/version identity was not cryptographically pinned during this run.
