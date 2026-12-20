"""Compare the native arithmetic with the actual Python receipt verifier."""

import random
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import receipts as r

PERIOD = "2026-12-20"
OTHER_PERIOD = "2026-12-19"


def fixture(case, directory):
    issued, at, published, generated, age, claim, tolerance, rows = case
    source = {
        "schema": "inventory-source/1", "source_name": r.SOURCE_NAME,
        "published_at": published, "unit": "units",
        "rows": [{"item": f"item_{i}", "period": PERIOD, "units": n}
                 for i, n in enumerate(rows)]
        or [{"item": "historical", "period": OTHER_PERIOD, "units": 9}],
    }
    source_bytes = r.canon(source)
    source_hash = r.digest(source_bytes)
    job = {
        "job_id": "rust-parity", "check": r.VERSION, "source_name": r.SOURCE_NAME,
        "period": PERIOD, "unit": "units", "source_sha256": source_hash,
        "verifier_sha256": "0" * 64, "max_abs_error": tolerance,
        "max_source_age_s": age, "issued_at": issued,
    }
    report = {
        "schema": "inventory-report/1", "source_name": r.SOURCE_NAME,
        "source_sha256": source_hash, "period": PERIOD, "unit": "units",
        "claimed_units": claim, "generated_at": generated,
    }
    source_path, report_path = directory / "source.json", directory / "report.json"
    source_path.write_bytes(source_bytes)
    report_path.write_bytes(r.canon(report))
    r.checked_job(job)
    try:
        _, checked = r.independently(job, source_path, report_path, at)
    except r.Pending as error:
        return {
            "source freshness not verified": "pending-freshness",
            "pinned source has no rows for requested period": "pending-rows",
        }[str(error)]
    except ValueError as error:
        return {
            "artifact timestamp outside job interval": "reject-time",
            "reported total differs from independently recomputed total": "reject-total",
        }[str(error)]
    return f"pass {checked['observations']} {checked['expected_units']}"


def cases():
    yield from [
        (100, 110, 100, 110, 10, 35, 0, [20, 15]),
        (100, 110, 100, 110, 10, 36, 0, [20, 15]),
        (100, 110, 100, 110, 10, 36, 1, [20, 15]),
        (100, 110, 100, 100, 10, 34, 1, [20, 15]),
        (100, 110, 99, 110, 10, 35, 0, [20, 15]),
        (100, 110, 111, 110, 10, 35, 0, [20, 15]),
        (110, 109, 109, 110, 10, 35, 0, [20, 15]),
        (100, 110, 100, 99, 10, 35, 0, [20, 15]),
        (100, 110, 100, 111, 10, 35, 0, [20, 15]),
        (100, 110, 100, 110, 10, 0, 0, []),
        (100, 110, 100, 110, 10, 0, 0, [0] * 100),
        (100, 110, 100, 110, 10, 10**8, 0, [10**8] * 100),
    ]
    rng = random.Random(90877)
    for _ in range(512):
        rows = [rng.randrange(100) for _ in range(rng.randrange(101))]
        yield (
            100, 110, rng.choice([99, 100, 110, 111]),
            rng.choice([99, 100, 110, 111]), 10,
            max(0, sum(rows) + rng.randrange(-3, 4)), rng.randrange(2), rows,
        )


def main():
    pilot = Path(__file__).resolve().parent
    all_cases = list(cases())
    lines = [" ".join(map(str, (*case[:-1], *case[-1]))) for case in all_cases]
    native = subprocess.run(
        ["cargo", "run", "--quiet", "--offline", "--locked"],
        cwd=pilot, input="\n".join(lines) + "\n", text=True,
        check=True, capture_output=True, timeout=30,
    ).stdout.splitlines()
    with tempfile.TemporaryDirectory() as tmp:
        reference = [fixture(case, Path(tmp)) for case in all_cases]
    for index, (actual, expected) in enumerate(zip(native, reference, strict=True), 1):
        if actual != expected:
            raise SystemExit(f"case {index}: Rust {actual!r}, Python {expected!r}")
    print(f"Rust matches the Python reference across {len(reference)} cases.")


if __name__ == "__main__":
    main()
