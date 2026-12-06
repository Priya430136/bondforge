"""Build BondForge and evaluate a representative bond through the HTTP API."""

from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DEADLINE_SECONDS = 180
SAMPLE_REQUEST = {
    "bond": {
        "name": "Yubi Challenge Sample 2030",
        "currency": "INR",
        "face_value": "1000",
        "redemption_value": "1000",
        "coupon_rate": "0.075",
        "coupon_frequency": 2,
        "issue_date": "2025-01-15",
        "dated_date": "2025-01-15",
        "maturity_date": "2030-01-15",
        "day_count_convention": "ACT_ACT_ICMA",
        "compounding_convention": "PERIODIC",
    },
    "settlement_date": "2026-06-15",
    "flat_yield": "0.0715",
    "include_schedule": False,
    "persist": False,
}


def remaining_time(deadline: float) -> float:
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("The sample evaluation exceeded the 180-second limit.")
    return seconds


def read_env_file(path: Path) -> tuple[str, dict[str, str]]:
    if not path.exists():
        source = ROOT / ".env.example"
        if not source.exists():
            raise FileNotFoundError("Neither .env nor .env.example exists at the repository root.")
        content = source.read_text(encoding="utf-8")
        path.write_text(content, encoding="utf-8")
    content = path.read_text(encoding="utf-8")
    values: dict[str, str] = {}
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")

    process_password = os.environ.get("POSTGRES_PASSWORD", "").strip()
    file_password = values.get("POSTGRES_PASSWORD", "")
    if process_password and process_password != "CHANGE_ME":
        return content, values
    if not file_password or file_password == "CHANGE_ME":
        generated = secrets.token_urlsafe(32)
        lines = content.splitlines()
        for index, line in enumerate(lines):
            if line.strip().startswith("POSTGRES_PASSWORD="):
                lines[index] = f"POSTGRES_PASSWORD={generated}"
                break
        else:
            lines.append(f"POSTGRES_PASSWORD={generated}")
        content = "\n".join(lines) + "\n"
        path.write_text(content, encoding="utf-8")
        values["POSTGRES_PASSWORD"] = generated
    return content, values


def main() -> int:
    if shutil.which("docker") is None:
        print("Docker was not found. Install Docker Desktop or Docker Engine and retry.", file=sys.stderr)
        return 2

    env_path = ROOT / ".env"
    try:
        _, env_values = read_env_file(env_path)
    except OSError as exc:
        print(f"Could not prepare local Compose configuration: {exc}", file=sys.stderr)
        return 2

    port = os.environ.get("API_PORT") or env_values.get("API_PORT") or "8000"
    api_base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    if not env.get("POSTGRES_PASSWORD") or env["POSTGRES_PASSWORD"] == "CHANGE_ME":
        env["POSTGRES_PASSWORD"] = env_values["POSTGRES_PASSWORD"]

    deadline = time.monotonic() + DEADLINE_SECONDS
    print("Building and starting BondForge with Docker Compose...")
    try:
        subprocess.run(
            ["docker", "compose", "up", "--build", "-d"],
            cwd=ROOT,
            env=env,
            check=True,
            timeout=remaining_time(deadline),
        )
        ready_url = f"{api_base}/api/v1/ready"
        while True:
            remaining_time(deadline)
            try:
                with urlopen(ready_url, timeout=min(3, remaining_time(deadline))) as response:
                    if response.status == 200:
                        break
            except (OSError, URLError):
                time.sleep(min(2, remaining_time(deadline)))

        request = Request(
            f"{api_base}/api/v1/pricing/calculate",
            data=json.dumps(SAMPLE_REQUEST).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=min(15, remaining_time(deadline))) as response:
            result = json.load(response)
        required_fields = ("clean_price", "dirty_price", "accrued_interest", "ytm", "risk_metrics")
        missing_fields = [field for field in required_fields if field not in result]
        if missing_fields:
            raise ValueError(f"Pricing response is missing required fields: {', '.join(missing_fields)}")
        print("Sample valuation succeeded:")
        for field in (
            "clean_price",
            "dirty_price",
            "accrued_interest",
            "ytm",
            "engine_version",
            "compute_time_ms",
        ):
            if field in result:
                print(f"  {field}: {result[field]}")
        risk = result.get("risk_metrics", {})
        for field in ("modified_duration", "dv01"):
            if field in risk:
                print(f"  {field}: {risk[field]}")
        print(f"Elapsed: {DEADLINE_SECONDS - remaining_time(deadline):.1f}s of a 180s limit")
        print("Services remain running. Stop them with: docker compose down")
        return 0
    except subprocess.TimeoutExpired:
        print("Docker startup exceeded the 180-second evaluation limit.", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        print(f"Docker Compose failed with exit code {exc.returncode}.", file=sys.stderr)
        return exc.returncode or 1
    except TimeoutError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, URLError, json.JSONDecodeError, ValueError) as exc:
        print(f"Sample API evaluation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
