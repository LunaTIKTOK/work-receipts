"""Private localhost fixture trial. No deployment, funds, tools, external data or model calls."""

import argparse
import base64
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from receipts import (
    VERSION,
    canon,
    checked_job,
    demo,
    digest,
    independently,
    load,
    public_fingerprint,
    sign_or_verify,
)

LIMIT = 512
PARAMS = {"fixture", "idempotency_key"}
FIXTURES = {
    "correct": "artifact.json",
    "wrong-period": "wrong-period.json",
    "wrong-total": "wrong-value.json",
}
GET_FILES = {
    "/v1/job": "job.json",
    "/v1/source": "source.json",
    "/v1/artifact/correct": "artifact.json",
    "/v1/artifact/wrong-period": "wrong-period.json",
    "/v1/artifact/wrong-total": "wrong-value.json",
    "/v1/verifier-key": "verifier.pub",
}
TOKEN = r"trial_[A-Za-z0-9_-]{43}"
KEY = r"[A-Za-z0-9_-]{8,64}"


def now():
    return int(time.time())


def connect(state):
    db = sqlite3.connect(state / "invites.sqlite", timeout=6)
    db.execute("PRAGMA synchronous=FULL")
    return db


def initialize(state):
    os.umask(0o077)
    demo(state)
    state.chmod(0o700)
    with closing(connect(state)) as db, db:
        db.execute("""CREATE TABLE invites(id TEXT PRIMARY KEY, token_sha TEXT UNIQUE NOT NULL,
          expires INTEGER NOT NULL, request_sha TEXT, result TEXT)""")
    return {"status": "initialized", "mode": "synthetic-loopback-only"}


def issue(state, operator):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", operator):
        raise ValueError("operator is only a local private label")
    token = "trial_" + secrets.token_urlsafe(32)
    expiry = now() + 3600
    with closing(connect(state)) as d, d:
        d.execute("BEGIN IMMEDIATE")
        if d.execute("SELECT count(*) FROM invites").fetchone()[0] >= 32:
            raise ValueError("fixture token limit")
        d.execute(
            "INSERT INTO invites(id,token_sha,expires) VALUES (?,?,?)",
            (operator, digest(token.encode("ascii")), expiry),
        )
    return {
        "token": token,
        "expires": expiry,
        "scope": "one synthetic acceptance per credential",
    }


def parse_body(body):
    def pairs(items):
        d = {}
        for k, v in items:
            if k in d:
                raise ValueError("duplicate field")
            d[k] = v
        return d

    x = json.loads(body.decode("utf-8"), object_pairs_hook=pairs)
    if type(x) is not dict or set(x) != PARAMS:
        raise ValueError("expected exactly fixture and idempotency_key")
    if type(x["fixture"]) is not str or x["fixture"] not in FIXTURES:
        raise ValueError("unknown fixed fixture")
    if type(x["idempotency_key"]) is not str or not re.fullmatch(
        KEY, x["idempotency_key"]
    ):
        raise ValueError("invalid idempotency key")
    return x


def result(state, token, what):
    at = now()
    rh = digest(canon(what))
    ph = digest(token.encode("ascii"))
    with closing(connect(state)) as d, d:
        d.execute("BEGIN IMMEDIATE")
        row = d.execute(
            "SELECT expires,request_sha,result FROM invites WHERE token_sha=?", (ph,)
        ).fetchone()
        if row is None or at >= row[0]:
            return 401, {
                "status": "denied",
                "reason": "missing, invalid or expired invitation",
            }
        if row[1]:
            if rh != row[1]:
                return 409, {
                    "status": "denied",
                    "reason": "trial already used for a different request",
                }
            return 200, json.loads(row[2])
        _, job = load(state / "job.json")
        checked_job(job)
        try:
            ah, criteria = independently(
                job, state / "source.json", state / FIXTURES[what["fixture"]], at
            )
        except Exception as e:
            # The publisher never sends arbitrary exception text, paths or database details.
            from receipts import Pending

            if isinstance(e, Pending):
                return 503, {
                    "status": "pending",
                    "reason": "pinned fixture unavailable or expired",
                }
            if isinstance(e, ValueError):
                return 422, {
                    "status": "rejected",
                    "reason": "fixture does not meet pinned criterion",
                }
            raise
        if what["fixture"] != "correct":
            return 503, {
                "status": "pending",
                "reason": "negative fixture configuration changed",
            }
        priv = state / "verifier.key"
        if public_fingerprint(priv, private=True) != job["verifier_sha256"]:
            return 503, {
                "status": "pending",
                "reason": "verifier configuration does not match pin",
            }
        payload = {
            "schema": "work-receipt/1",
            "status": "accepted",
            "job_id": job["job_id"],
            "job_sha256": digest(canon(job)),
            "check": VERSION,
            "artifact_sha256": ah,
            "source_sha256": job["source_sha256"],
            "verified_at": at,
            "verifier_sha256": job["verifier_sha256"],
            "criteria": criteria,
        }
        value = {
            "status": "accepted",
            "trial_state": "sealed",
            "receipt": {
                "payload": payload,
                "signature": base64.b64encode(sign_or_verify(payload, priv)).decode(),
            },
        }
        d.execute(
            "UPDATE invites SET request_sha=?,result=? WHERE token_sha=?",
            (rh, canon(value).decode(), ph),
        )
    return 200, value


def manifest(state):
    _, j = load(state / "job.json")
    checked_job(j)
    return {
        "service": "Petit Lapin synthetic Work Receipt trial",
        "contract_version": "1",
        "transport": "HTTP loopback only; not a public deployment",
        "trial": {
            "method": "POST",
            "path": "/v1/trial",
            "auth": "Bearer <invitation>",
            "max_body_bytes": LIMIT,
            "request": {
                "type": "object",
                "additionalProperties": False,
                "required": ["fixture", "idempotency_key"],
                "properties": {
                    "fixture": {"enum": list(FIXTURES)},
                    "idempotency_key": {"type": "string", "pattern": "^" + KEY + "$"},
                },
            },
            "responses": {
                "200": "one accepted signed synthetic receipt or exact retry",
                "400": "invalid contract",
                "401": "missing/invalid/expired invite",
                "409": "different request after acceptance",
                "413": "too large",
                "415": "unsupported media or transfer encoding",
                "422": "criterion rejected; no receipt, invite not consumed",
                "503": "fixture or worker unavailable; no new acceptance assured",
            },
        },
        "trial_limit": "one accepted request per credential, not identity; same request safe to retry until expiration",
        "verifier": {
            "algorithm": "Ed25519",
            "sha256_spki_der": j["verifier_sha256"],
            "key_path": "/v1/verifier-key",
            "job_path": "/v1/job",
            "source_path": "/v1/source",
            "artifact_path": "/v1/artifact/{fixture}",
            "trust": "establish buyer job and key pin independently of this endpoint",
        },
        "scope": "synthetic artifact acceptance only; no payment, escrow, delegation or general truth claim",
    }


class BoundServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    workers = threading.BoundedSemaphore(12)

    def process_request(self, request, addr):
        if not self.workers.acquire(blocking=False):
            try:
                request.sendall(
                    b"HTTP/1.0 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, addr)
        except BaseException:
            self.workers.release()
            raise

    def process_request_thread(self, request, addr):
        try:
            super().process_request_thread(request, addr)
        finally:
            self.workers.release()

    def handle_error(self, *_):
        pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def setup(self):
        self.request.settimeout(2)
        super().setup()

    def log_message(self, *_):
        pass

    def send_bytes(self, code, body, ctype):
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
        except (OSError, TimeoutError):
            pass

    def send_json(self, code, x):
        self.send_bytes(code, canon(x), "application/json")

    def do_GET(self):
        try:
            if self.path == "/v1/manifest":
                return self.send_json(200, manifest(self.server.state))
            if self.path in GET_FILES:
                name = GET_FILES[self.path]
                with (self.server.state / name).open("rb") as f:
                    raw = f.read(65537)
                if len(raw) > 65536:
                    raise ValueError("fixture beyond configured size")
                return self.send_bytes(
                    200,
                    raw,
                    "application/x-pem-file"
                    if name.endswith(".pub")
                    else "application/json",
                )
            return self.send_json(404, {"status": "not_found"})
        except Exception:
            return self.send_json(
                503, {"status": "pending", "reason": "fixture unavailable"}
            )

    def do_POST(self):
        if self.path != "/v1/trial":
            return self.send_json(404, {"status": "not_found"})
        headers = self.headers
        if headers.get_all("Transfer-Encoding") or headers.get_all("Content-Encoding"):
            return self.send_json(
                415, {"status": "denied", "reason": "unsupported encoding"}
            )
        lengths = headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,8}", lengths[0]):
            return self.send_json(
                400, {"status": "denied", "reason": "one content length required"}
            )
        length = int(lengths[0])
        if length > LIMIT:
            return self.send_json(413, {"status": "denied", "reason": "body too large"})
        if headers.get_all("Content-Type", []) != ["application/json"]:
            return self.send_json(
                415, {"status": "denied", "reason": "only application/json accepted"}
            )
        token = headers.get_all("Authorization", [])
        if len(token) != 1 or not re.fullmatch("Bearer " + TOKEN, token[0]):
            return self.send_json(
                401,
                {
                    "status": "denied",
                    "reason": "missing, invalid or expired invitation",
                },
            )
        try:
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError()
            what = parse_body(body)
        except (ValueError, OSError, RecursionError):
            return self.send_json(
                400, {"status": "denied", "reason": "invalid trial request"}
            )
        try:
            code, value = result(self.server.state, token[0][7:], what)
        except Exception:
            return self.send_json(
                503,
                {
                    "status": "pending",
                    "reason": "trial unavailable; retry exact request",
                },
            )
        # Private test-only flag to force a client timeout after the durable commit.
        if code == 200 and self.server.reply_delay:
            time.sleep(self.server.reply_delay)
        return self.send_json(code, value)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sp = p.add_subparsers(dest="cmd", required=True)
    for cmd in ("init", "invite", "serve"):
        a = sp.add_parser(cmd)
        a.add_argument("--state", type=Path, required=True)
        if cmd == "invite":
            a.add_argument("--operator", required=True)
        if cmd == "serve":
            a.add_argument("--port", type=int, default=0)
            a.add_argument("--test-reply-delay", type=float, default=0)
    args = p.parse_args()
    try:
        if args.cmd == "init":
            print(canon(initialize(args.state)).decode())
        elif args.cmd == "invite":
            print(canon(issue(args.state, args.operator)).decode())
        else:
            if not 0 <= args.test_reply_delay <= 2:
                raise ValueError("invalid reply delay")
            with closing(connect(args.state)) as db:
                db.execute("SELECT 1 FROM invites LIMIT 1")
            manifest(args.state)
            with BoundServer(("127.0.0.1", args.port), Handler) as server:
                server.state = args.state
                server.reply_delay = args.test_reply_delay
                print(
                    json.dumps(
                        {
                            "url": f"http://127.0.0.1:{server.server_port}",
                            "mode": "loopback-only",
                        }
                    ),
                    flush=True,
                )
                server.serve_forever()
    except (OSError, ValueError, sqlite3.Error) as e:
        print(json.dumps({"status": "error", "reason": str(e)}), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
