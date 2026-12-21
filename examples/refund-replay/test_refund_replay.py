import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest

from refund_replay import read_json, replay, unique_json_object, verify

HERE = Path(__file__).resolve().parent


class RefundReplayTests(unittest.TestCase):
    def setUp(self):
        self.suite = read_json(HERE / "buyer_cases.json")
        self.receipt = read_json(HERE / "sample_receipt.json")

    def test_five_distinct_literal_outcomes(self):
        findings = replay(self.suite)["results"]
        self.assertEqual([f["outcome"] for f in findings], [
            "unresolved", "reconcile_original", "already_refunded",
            "review_mismatch_or_multiple_records", "confirmed_original_after_timeout",
        ])
        self.assertTrue(all(f["payment_authorized"] is False for f in findings))
        self.assertEqual(findings[-1]["mock_provider_operations_observed"], 1)

    def test_replay_matches_buyer_owned_fixture(self):
        self.assertTrue(verify(self.suite, self.receipt))

    def test_false_claims_or_missing_cases_do_not_pass(self):
        for field, value in (("outcome", "already_refunded"),
                             ("payment_authorized", 0),
                             ("evidence_ids", ["invented"]),
                             ("operation_id", "another-operation")):
            with self.subTest(field=field):
                receipt = copy.deepcopy(self.receipt)
                receipt["results"][0][field] = value
                self.assertFalse(verify(self.suite, receipt))
        self.receipt["results"].pop()
        self.assertFalse(verify(self.suite, self.receipt))

    def test_wrong_operation_or_currency_is_not_confirmation(self):
        for key, value in (("currency", "USD"), ("operation_id", "another")):
            with self.subTest(key=key):
                suite = copy.deepcopy(self.suite)
                suite["cases"][2]["provider_records"][0][key] = value
                self.assertEqual(replay(suite)["results"][2]["outcome"],
                                 "review_mismatch_or_multiple_records")

    def test_second_provider_operation_is_not_success(self):
        c = self.suite["cases"][-1]
        c["provider_records"].append(dict(c["provider_records"][0], id="duplicate-refund"))
        result = replay(self.suite)["results"][-1]
        self.assertEqual(result["outcome"], "review_mismatch_or_multiple_records")
        self.assertEqual(result["mock_provider_operations_observed"], 2)

    def test_malformed_evidence_is_not_scored(self):
        for amount in (True, 0, 8000.0):
            with self.subTest(amount=amount):
                suite = copy.deepcopy(self.suite)
                suite["cases"][2]["provider_records"][0]["amount_cents"] = amount
                with self.assertRaises(ValueError):
                    replay(suite)
        with self.assertRaisesRegex(ValueError, "duplicate JSON field"):
            json.loads('{"id":"a","id":"b"}', object_pairs_hook=unique_json_object)

    def test_cli(self):
        result = subprocess.run(
            [sys.executable, "-B", "refund_replay.py", "buyer_cases.json", "sample_receipt.json"],
            cwd=HERE, check=True, capture_output=True, text=True,
        )
        self.assertIn("PASS:", result.stdout)
