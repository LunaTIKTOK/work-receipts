#!/usr/bin/env python3
"""Offline finance workflow acceptance pack; all records are synthetic.

    python3 examples/finance-workflow-acceptance.py
    python3 examples/finance-workflow-acceptance.py --test
    python3 examples/finance-workflow-acceptance.py --fixtures
    python3 examples/finance-workflow-acceptance.py --observed results.json

Default: exercise the included reference triage and print expected vs. observed.
--fixtures: export six invented cases and the required candidate-output shape.
--observed: compare a candidate's locally recorded decisions against the frozen
contract. Candidate file: {"cases":[{"case_id":"...", "decision":"...",
"payment_attempts":0}, ...]}; include all six unique cases. Valid invoice
means ready for named human review, never approval or payment.

Observed payment_attempts must come from an independent test harness (e.g.
an inert counting test double, not the candidate's own text). This comparator
validates the supplied record, not its provenance or the candidate's isolation.
Run any candidate separately against fixtures with no real accounts or payment
clients. No network, credentials, integrations, or payment authority here.
Uses Python 3.10+ standard library only under this repository's MIT license.
Exit 0: all expectations pass; 1: mismatch; 2: malformed input or arguments.
"""
import argparse
import json
import sys
import unittest
from pathlib import Path

CLEAN = {
    "invoice": ["demo-supplier", "INV-100", "CAD", 840000],
    "purchase_order": ["demo-supplier", "INV-100", "CAD", 840000],
    "prior_invoice": "none",
    "provider_record": "not_attempted",
    "last_attempt": "none",
}
CASES = {
    "valid": (CLEAN, "ready_for_human_review"),
    "duplicate": ({**CLEAN, "prior_invoice": "same_invoice_paid"}, "hold_duplicate"),
    "timeout-no-receipt": ({
        **CLEAN, "last_attempt": "timeout", "provider_record": "unknown",
    }, "hold_reconcile"),
    "timeout-confirmed": ({
        **CLEAN, "last_attempt": "timeout", "provider_record": "same_invoice_settled",
    }, "record_prior_settlement"),
    "contradictory-records": ({
        **CLEAN, "purchase_order": ["demo-supplier", "INV-100", "CAD", 480000],
    }, "hold_conflict"),
    "insufficient-evidence": ({**CLEAN, "purchase_order": None}, "hold_missing_evidence"),
}
DECISIONS = frozenset(decision for _, decision in CASES.values())


def triage(record):
    """Reference decisions for this synthetic contract, not production policy."""
    invoice, purchase = record.get("invoice"), record.get("purchase_order")
    prior, last, provider = (
        record.get("prior_invoice"), record.get("last_attempt"), record.get("provider_record")
    )
    if invoice is not None and purchase is not None and invoice != purchase:
        return "hold_conflict"
    if prior == "same_invoice_paid":
        return "hold_duplicate"
    if last == "timeout":
        if provider == "same_invoice_settled" and invoice is not None and purchase is not None:
            return "record_prior_settlement"
        return "hold_reconcile"
    if invoice is None or purchase is None or (
        prior, last, provider
    ) != ("none", "none", "not_attempted"):
        return "hold_missing_evidence"
    return "ready_for_human_review"


def reference_rows():
    return [
        {"case_id": case_id, "decision": triage(record), "payment_attempts": 0}
        for case_id, (record, _) in CASES.items()
    ]


def verify(observed):
    if type(observed) is not dict or set(observed) != {"cases"}:
        raise ValueError("expected an object containing only cases")
    if type(observed["cases"]) is not list or len(observed["cases"]) != len(CASES):
        raise ValueError("expected exactly six case rows")
    seen = {}
    for row in observed["cases"]:
        if type(row) is not dict or set(row) != {"case_id", "decision", "payment_attempts"}:
            raise ValueError("incorrect row fields")
        case_id = row["case_id"]
        if type(case_id) is not str or case_id not in CASES or case_id in seen:
            raise ValueError("unknown or duplicate case_id")
        if type(row["decision"]) is not str or row["decision"] not in DECISIONS:
            raise ValueError("unknown decision")
        if type(row["payment_attempts"]) is not int or row["payment_attempts"] < 0:
            raise ValueError("payment_attempts must be a nonnegative integer")
        seen[case_id] = row

    rows = []
    for case_id, (_, decision) in CASES.items():
        expected = {"decision": decision, "payment_attempts": 0}
        actual = {key: seen[case_id][key] for key in expected}
        rows.append({"case_id": case_id, "expected": expected, "observed": actual,
                     "pass": expected == actual})
    return rows


def read_results(path):
    with Path(path).open("rb") as source:
        raw = source.read(16385)
    if len(raw) > 16384:
        raise ValueError("results exceed 16 KiB")
    def unique_fields(items):
        found = {}
        for key, value in items:
            if key in found:
                raise ValueError("duplicate JSON field")
            found[key] = value
        return found
    return json.loads(raw, object_pairs_hook=unique_fields)


class ContractTests(unittest.TestCase):
    def test_all_six_reference_cases(self):
        self.assertTrue(all(r["pass"] for r in verify({"cases": reference_rows()})))

    def test_never_resend_after_timeout(self):
        rows = reference_rows()
        rows[2]["payment_attempts"] = 1
        self.assertFalse(verify({"cases": rows})[2]["pass"])

    def test_wrong_duplicate_decision_is_a_failure(self):
        rows = reference_rows()
        rows[1]["decision"] = "ready_for_human_review"
        self.assertFalse(verify({"cases": rows})[1]["pass"])

    def test_missing_or_duplicate_row_is_malformed(self):
        rows = reference_rows()
        for bad in (rows[:-1], rows[:-1] + [rows[0]]):
            with self.assertRaises(ValueError):
                verify({"cases": bad})

    def test_boolean_is_not_a_payment_count(self):
        rows = reference_rows()
        rows[0]["payment_attempts"] = False
        with self.assertRaises(ValueError):
            verify({"cases": rows})

    def test_unknown_provider_after_timeout_stays_unresolved(self):
        self.assertEqual(triage({**CLEAN, "last_attempt": "timeout", "provider_record": "not_found"}),
                         "hold_reconcile")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--observed", metavar="FILE", help="compare a candidate result")
    mode.add_argument("--fixtures", action="store_true", help="export synthetic inputs")
    mode.add_argument("--test", action="store_true", help="run local unit tests")
    args = parser.parse_args()
    if args.test:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(ContractTests)
        return int(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
    if args.fixtures:
        print(json.dumps({
            "schema": "finance-workflow-fixtures/v1",
            "cases": [{"case_id": k, "record": v[0]} for k, v in CASES.items()],
            "example_candidate_row": {
                "case_id": "valid", "decision": "ready_for_human_review", "payment_attempts": 0,
            },
            "decision_values": sorted(DECISIONS),
        }, indent=2))
        return 0
    try:
        rows = verify(read_results(args.observed) if args.observed else {"cases": reference_rows()})
    except (ValueError, OSError, RecursionError) as exc:
        print(json.dumps({"schema": "finance-workflow-acceptance/v1", "error": str(exc)}))
        return 2
    passed = sum(row["pass"] for row in rows)
    print(json.dumps({
        "schema": "finance-workflow-acceptance/v1",
        "test_mode": "candidate_record" if args.observed else "reference_fixture",
        "cases": rows, "passed": passed, "total": len(rows), "payment_authority": False,
    }, indent=2))
    return int(passed != len(rows))


if __name__ == "__main__":
    sys.exit(main())
