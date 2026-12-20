"""Buyer regression tests and end-to-end replay of the local HTTP producer."""

import base64
import json
import sqlite3
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import receipts as r
from test_trial import Trial


class Buyer(Trial):
    def setUp(self):
        super().setUp()
        self.db = self.root / "buyer.sqlite"
        self.script = Path(__file__).resolve().parent / "buyer.py"

    def buyer(self, cmd, *args, code=0):
        p = subprocess.run(
            [
                sys.executable,
                "-B",
                str(self.script),
                "--db",
                str(self.db),
                cmd,
                *map(str, args),
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return json.loads(p.stdout)

    def prepare(self, u):
        for route, name in [
            ("/v1/job", "job"),
            ("/v1/source", "src"),
            ("/v1/artifact/correct", "artifact"),
            ("/v1/verifier-key", "pub"),
        ]:
            status, body = self.call(u, route)
            self.assertEqual(status, 200)
            (self.root / name).write_bytes(body)

    def pin(self, code=0, deadline=None):
        if deadline is None:
            deadline = (
                self.deadline if hasattr(self, "deadline") else int(time.time()) + 120
            )
        self.deadline = deadline
        return self.buyer(
            "pin",
            "--job",
            self.root / "job",
            "--source",
            self.root / "src",
            "--public-key",
            self.root / "pub",
            "--accept-by",
            deadline,
            code=code,
        )

    def request_receipt(self, u):
        status, body = self.call(u, body=self.request())
        self.assertEqual(status, 200)
        obj = json.loads(body)["receipt"]
        (self.root / "receipt").write_bytes(r.canon(obj))
        return obj

    def buy(self, code=0, **kwargs):
        return self.buyer(
            "accept",
            "--job-id",
            kwargs.get("job", "inventory-001"),
            "--source",
            self.root / kwargs.get("source", "src"),
            "--artifact",
            self.root / kwargs.get("artifact", "artifact"),
            "--public-key",
            self.root / kwargs.get("key", "pub"),
            "--receipt",
            self.root / kwargs.get("receipt", "receipt"),
            code=code,
        )

    def wait_after_pin(self):
        with sqlite3.connect(self.db) as d:
            t = d.execute("SELECT pinned_at FROM buyer_jobs").fetchone()[0]
        time.sleep(max(0, t + 1.035 - time.time()))

    def acceptance_count(self):
        with sqlite3.connect(self.db) as d:
            return d.execute("SELECT count(*) FROM buyer_acceptances").fetchone()[0]

    def test_buyer_requires_prior_independent_pin(self):
        with self.server() as u:
            self.prepare(u)
            self.request_receipt(u)
            self.assertIn("not pinned", self.buy(code=2)["reason"])
            self.pin()
            self.assertIn("outside buyer acceptance window", self.buy(code=2)["reason"])
            self.assertEqual(self.acceptance_count(), 0)

    def test_buyer_acceptance_once_under_concurrency_and_reopen(self):
        with self.server() as u:
            self.prepare(u)
            self.assertEqual(self.pin(), self.pin())
            self.wait_after_pin()
            self.request_receipt(u)
        with ThreadPoolExecutor(max_workers=6) as pool:
            result = list(pool.map(lambda _: self.buy(), range(6)))
        self.assertEqual(sum(not x["replay"] for x in result), 1)
        self.assertEqual(len({x["receipt_sha256"] for x in result}), 1)
        self.assertEqual(result[0]["checks"]["expected_units"], 35)
        self.assertEqual(self.acceptance_count(), 1)
        self.assertTrue(self.buy()["replay"])
        self.assertIn(
            "cannot replace", self.pin(code=2, deadline=self.deadline + 1)["reason"]
        )

    def test_buyer_rejects_substitutes_without_consuming(self):
        with self.server() as u:
            self.prepare(u)
            self.pin()
            self.wait_after_pin()
            obj = self.request_receipt(u)
        (self.root / "wrong-source").write_bytes(
            (self.root / "src").read_bytes() + b"\n"
        )
        self.assertIn(
            "source differs", self.buy(code=2, source="wrong-source")["reason"]
        )
        _, report = r.load(self.root / "artifact")
        for name, change, prefix in [
            ("wrong-value", {"claimed_units": 36}, "reported total"),
            (
                "wrong-period",
                {"period": "2026-12-16", "claimed_units": 12},
                "artifact period",
            ),
            (
                "wrong-version",
                {"schema": "inventory-report/2"},
                "invalid artifact schema",
            ),
        ]:
            (self.root / name).write_bytes(r.canon(dict(report, **change)))
            self.assertIn(prefix, self.buy(code=2, artifact=name)["reason"])
        (self.root / "repacked").write_bytes(
            (self.root / "artifact").read_bytes() + b"\n"
        )
        self.assertIn(
            "artifact digest", self.buy(code=2, artifact="repacked")["reason"]
        )
        sig = bytearray(base64.b64decode(obj["signature"]))
        sig[0] ^= 1
        (self.root / "bad-sig").write_bytes(
            r.canon(dict(obj, signature=base64.b64encode(sig).decode()))
        )
        self.assertIn(
            "signature invalid", self.buy(code=2, receipt="bad-sig")["reason"]
        )
        other = self.root / "other"
        r.demo(other)
        (self.root / "wrong-key").write_bytes((other / "verifier.pub").read_bytes())
        self.assertIn("signer differs", self.buy(code=2, key="wrong-key")["reason"])
        self.assertEqual(self.acceptance_count(), 0)
        self.assertEqual(self.buy()["status"], "accepted")

    def test_buyer_deadline_no_fresh_acceptance_after_expiry(self):
        import buyer

        with self.server() as u:
            self.prepare(u)
            self.pin()
            self.wait_after_pin()
            self.request_receipt(u)
        with (
            buyer.open_db(self.db) as conn,
            patch("buyer.time.time", return_value=self.deadline + 1),
        ):
            with self.assertRaisesRegex(ValueError, "window has closed"):
                buyer.accept(
                    conn,
                    "inventory-001",
                    *(self.root / x for x in ("src", "artifact", "pub", "receipt")),
                )
        self.assertEqual(self.acceptance_count(), 0)


if __name__ == "__main__":
    suite = unittest.TestSuite(
        Buyer(name)
        for name in unittest.defaultTestLoader.getTestCaseNames(Buyer)
        if name.startswith("test_buyer_")
    )
    raise SystemExit(
        not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()
    )
