"""Actual localhost HTTP acceptance, restart and key-pin tests."""

import json
import select
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = sys.executable


class Trial(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.state = self.root / "state"
        self.cli("init")
        self.invite = self.cli("invite", "--operator", "one")["token"]

    def cli(self, *args, code=0):
        p = subprocess.run(
            [
                PY,
                "-B",
                str(HERE / "trial.py"),
                args[0],
                "--state",
                str(self.state),
                *args[1:],
            ],
            text=True,
            capture_output=True,
            timeout=8,
        )
        self.assertEqual(p.returncode, code, p.stderr)
        return json.loads(p.stdout) if p.stdout else None

    @contextmanager
    def server(self, delay=0):
        proc = subprocess.Popen(
            [
                PY,
                "-B",
                str(HERE / "trial.py"),
                "serve",
                "--state",
                str(self.state),
                "--test-reply-delay",
                str(delay),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
            yield json.loads(proc.stdout.readline())["url"]
        finally:
            proc.terminate()
            try:
                proc.communicate(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate(timeout=4)

    def call(
        self, url, path="/v1/trial", body=None, token="default", timeout=2, headers=None
    ):
        h = {}
        if body is not None:
            h["Content-Type"] = "application/json"
            token = self.invite if token == "default" else token
            if token:
                h["Authorization"] = "Bearer " + token
        if headers:
            h.update(headers)
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        req = urllib.request.Request(url + path, headers=h, data=body)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as f:
                return f.status, f.read()
        except urllib.error.HTTPError as ex:
            return ex.code, ex.read()

    def request(self, fixture="correct", key="idemp_test1"):
        return dict(fixture=fixture, idempotency_key=key)

    def rows(self):
        with sqlite3.connect(self.state / "invites.sqlite") as d:
            return d.execute(
                "SELECT id,token_sha,request_sha,result FROM invites ORDER BY id"
            ).fetchall()

    def test_manifest_public_only_no_source_access_or_scope_escape(self):
        with self.server() as u:
            s, b = self.call(u, "/v1/manifest")
            m = json.loads(b)
            self.assertEqual((s, m["trial"]["auth"]), (200, "Bearer <invitation>"))
            self.assertEqual(m["trial"]["max_body_bytes"], 512)
            self.assertEqual(len(m["verifier"]["sha256_spki_der"]), 64)
            for path in (
                "/verifier.key",
                "/v1/source?url=https://example.org",
                "/v1/artifact/../verifier.key",
                "/v1/tools",
                "/v1/pay",
            ):
                self.assertEqual(self.call(u, path)[0], 404)

    def test_credential_authentication_and_one_per_operator(self):
        self.cli("invite", "--operator", "one", code=2)
        with self.server() as u:
            for token in (None, "trial_" + "a" * 43):
                self.assertEqual(self.call(u, body=self.request(), token=token)[0], 401)
            self.assertIsNone(self.rows()[0][2])
            self.assertNotIn(
                self.invite,
                (self.state / "invites.sqlite").read_bytes().decode("latin-1"),
            )

    def test_negative_and_malformed_inputs_never_spend_then_valid_recovers(self):
        with self.server() as u:
            for b in (
                dict(self.request(), url="https://example.org"),
                dict(self.request(), path="/etc/passwd"),
                b'{"fixture":"correct","fixture":"correct","idempotency_key":"idemp_test1"}',
                self.request("tell-dot-to-act"),
                b"\xff",
            ):
                self.assertEqual(self.call(u, body=b)[0], 400)
            self.assertEqual(self.call(u, body=b" " * (512 + 1))[0], 413)
            self.assertEqual(
                self.call(
                    u, body=self.request(), headers={"Content-Type": "text/plain"}
                )[0],
                415,
            )
            for f in ("wrong-period", "wrong-total"):
                self.assertEqual(self.call(u, body=self.request(f))[0], 422)
            self.assertIsNone(self.rows()[0][2])
            self.assertEqual(self.call(u, body=self.request())[0], 200)
            self.assertEqual(self.call(u, body=self.request("wrong-period"))[0], 409)
            self.assertEqual(self.call(u, body=self.request(key="idemp_test2"))[0], 409)

    def test_client_recomputes_and_verifies_signature(self):
        with self.server() as u:
            s, b = self.call(u, body=self.request())
            self.assertEqual(s, 200)
            r = json.loads(b)["receipt"]
            (self.root / "receipt.json").write_text(json.dumps(r))
            for path, filename in (
                ("/v1/job", "job"),
                ("/v1/source", "source"),
                ("/v1/artifact/correct", "artifact"),
                ("/v1/verifier-key", "pub"),
            ):
                status, body = self.call(u, path)
                self.assertEqual(status, 200)
                (self.root / filename).write_bytes(body)
            options = [
                "--job",
                self.root / "job",
                "--source",
                self.root / "source",
                "--artifact",
                self.root / "artifact",
                "--public-key",
                self.root / "pub",
                "--receipt",
                self.root / "receipt.json",
            ]
            p = subprocess.run(
                [PY, "-B", str(HERE / "receipts.py"), "verify", *map(str, options)],
                capture_output=True,
                text=True,
                timeout=8,
            )
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            x = json.loads(p.stdout)
            self.assertEqual(
                (x["status"], x["checks"]["expected_units"]), ("verified", 35)
            )

    def test_concurrent_duplicates_and_retry_after_process_restart(self):
        with self.server() as u:
            with ThreadPoolExecutor(max_workers=8) as pool:
                out = list(
                    pool.map(
                        lambda _: self.call(u, body=self.request(), timeout=6), range(8)
                    )
                )
            self.assertEqual([x[0] for x in out], [200] * 8)
            self.assertEqual(len({x[1] for x in out}), 1)
            self.assertEqual(sum(x[2] is not None for x in self.rows()), 1)
        with self.server() as u:
            self.assertEqual(self.call(u, body=self.request()), out[0])

    def test_timeout_after_commit_then_retry_recovers_same_receipt(self):
        with self.server(0.5) as u:
            with self.assertRaises(TimeoutError):
                self.call(u, body=self.request(), timeout=0.1)
            until = time.monotonic() + 1
            while time.monotonic() < until and self.rows()[0][3] is None:
                time.sleep(0.01)
            accepted = self.rows()[0][3]
            self.assertIsNotNone(accepted)
        with self.server() as u:
            self.assertEqual(
                self.call(u, body=self.request()), (200, accepted.encode())
            )
            self.assertEqual(sum(x[2] is not None for x in self.rows()), 1)

    def test_one_per_each_credential_token_scope_not_identity(self):
        second = self.cli("invite", "--operator", "two")["token"]
        with self.server() as u:
            self.assertEqual(self.call(u, body=self.request())[0], 200)
            self.assertEqual(
                self.call(u, body=self.request(key="idemp_second"), token=second)[0],
                200,
            )
            self.assertEqual(sum(x[2] is not None for x in self.rows()), 2)


if __name__ == "__main__":
    unittest.main()
