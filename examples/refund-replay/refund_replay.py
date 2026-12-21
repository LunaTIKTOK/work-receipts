"""Recompute a buyer's fixed synthetic refund checks. No payment client."""

import argparse
import json
from pathlib import Path

VERSION = "refund-replay-v1"
STATUSES = {"pending", "succeeded"}
CLAIMS = {"refunded", "timed_out"}


def require_fields(value, required):
    if type(value) is not dict or set(value) != set(required.split()):
        raise ValueError(f"expected fields: {required}")


def nonempty(value):
    return type(value) is str and bool(value) and value == value.strip()


def positive_cents(value):
    return type(value) is int and value > 0


def evaluate(case):
    require_fields(case, "id operation_id amount_cents currency claim provider_records")
    if not all(nonempty(case[key]) for key in ("id", "operation_id")):
        raise ValueError("expected explicit case and operation IDs")
    if not positive_cents(case["amount_cents"]) or case["currency"] != "CAD":
        raise ValueError("expected positive integer cents in CAD")
    if not nonempty(case["claim"]) or case["claim"] not in CLAIMS:
        raise ValueError("unknown agent claim")
    records = case["provider_records"]
    if type(records) is not list:
        raise ValueError("expected provider records")

    ids, exact = set(), []
    for record in records:
        require_fields(record, "id operation_id amount_cents currency status")
        if not all(nonempty(record[key]) for key in ("id", "operation_id", "currency", "status")):
            raise ValueError("invalid provider record")
        if record["id"] in ids:
            raise ValueError("duplicate provider record ID")
        ids.add(record["id"])
        if not positive_cents(record["amount_cents"]) or record["status"] not in STATUSES:
            raise ValueError("invalid provider amount or status")
        if all(record[key] == case[key] for key in ("operation_id", "amount_cents", "currency")):
            exact.append(record)

    # This fixture's records are distinct mock provider operations, not log events.
    # Multiple operations, even one matching, require investigation.
    if not records:
        outcome = "unresolved"
    elif len(records) != 1 or len(exact) != 1:
        outcome = "review_mismatch_or_multiple_records"
    elif exact[0]["status"] == "pending":
        outcome = "reconcile_original"
    elif case["claim"] == "timed_out":
        outcome = "confirmed_original_after_timeout"
    else:
        outcome = "already_refunded"

    return {
        "case_id": case["id"],
        "operation_id": case["operation_id"],
        "outcome": outcome,
        "evidence_ids": sorted(ids),
        "payment_authorized": False,
        "mock_provider_operations_observed": len(records),
    }


def replay(suite):
    require_fields(suite, "version cases")
    if suite["version"] != VERSION or type(suite["cases"]) is not list:
        raise ValueError("unsupported suite")
    if not suite["cases"]:
        raise ValueError("empty suite")
    results = [evaluate(case) for case in suite["cases"]]
    if len({result["case_id"] for result in results}) != len(results):
        raise ValueError("duplicate case ID")
    return {"version": VERSION, "results": results}


def unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON field: {key}")
        result[key] = value
    return result


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_json_object)


def verify(suite, submitted):
    # Canonical JSON comparison also distinguishes booleans from integers.
    return json.dumps(replay(suite), sort_keys=True) == json.dumps(submitted, sort_keys=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("buyer_suite", type=Path, help="buyer-owned synthetic cases")
    parser.add_argument("submitted_receipt", type=Path, nargs="?")
    args = parser.parse_args()
    try:
        suite = read_json(args.buyer_suite)
        if args.submitted_receipt is None:
            print(json.dumps(replay(suite), indent=2))
            return 0
        if verify(suite, read_json(args.submitted_receipt)):
            print("PASS: receipt matches independent offline replay")
            return 0
        print("FAIL: receipt differs from independent offline replay")
        return 1
    except (ValueError, OSError) as error:
        parser.exit(2, f"Invalid input: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
