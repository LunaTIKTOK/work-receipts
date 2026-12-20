"""Buyer-side inventory receipt verifier. No network, agent calls or payments."""

import argparse
import json
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

import receipts as r


def exact_bytes(path, max_size=r.MAX):
    with path.open("rb") as f:
        body = f.read(max_size + 1)
    r.ensure(0 < len(body) <= max_size, "missing or oversized input")
    return body


def open_db(path):
    db = sqlite3.connect(path, timeout=5)
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript("""
      CREATE TABLE IF NOT EXISTS buyer_jobs (
        job_id TEXT PRIMARY KEY, job_bytes BLOB NOT NULL, source_sha TEXT NOT NULL,
        key_sha TEXT NOT NULL, pinned_at INTEGER NOT NULL, accept_by INTEGER NOT NULL
      );
      CREATE TABLE IF NOT EXISTS buyer_acceptances (
        job_id TEXT PRIMARY KEY REFERENCES buyer_jobs(job_id),
        receipt_sha TEXT NOT NULL, artifact_sha TEXT NOT NULL,
        output TEXT NOT NULL
      );
    """)
    return db


def pin(db, job, source, public_key, accept_by):
    raw_job = exact_bytes(job)
    j = r.parse(raw_job)
    r.checked_job(j)
    raw_source = exact_bytes(source)
    r.ensure(r.digest(raw_source) == j["source_sha256"], "source differs from job pin")
    r.checked_source(r.parse(raw_source))
    with tempfile.TemporaryDirectory() as tmp:
        pub = Path(tmp) / "verifier.pub"
        pub.write_bytes(exact_bytes(public_key, 4096))
        k = r.public_fingerprint(pub)
    r.ensure(k == j["verifier_sha256"], "signer differs from job pin")
    now = int(time.time())
    r.ensure(
        j["issued_at"] <= now < accept_by <= j["issued_at"] + 86400,
        "deadline must be future and within one day of job issue",
    )
    with db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute(
            "SELECT job_bytes, source_sha, key_sha, accept_by FROM buyer_jobs WHERE job_id=?",
            (j["job_id"],),
        ).fetchone()
        fields = (raw_job, j["source_sha256"], k, accept_by)
        if old is not None:
            r.ensure(old == fields, "cannot replace a pinned buyer job")
        else:
            db.execute(
                "INSERT INTO buyer_jobs VALUES (?,?,?,?,?,?)",
                (j["job_id"], raw_job, j["source_sha256"], k, now, accept_by),
            )
    return {
        "status": "pinned",
        "job_id": j["job_id"],
        "job_sha256": r.digest(r.canon(j)),
        "source_sha256": j["source_sha256"],
        "signer_sha256": k,
        "accept_by": accept_by,
    }


def accept(db, job_id, source, artifact, public_key, receipt):
    row = db.execute(
        "SELECT job_bytes, source_sha, key_sha, pinned_at, accept_by "
        "FROM buyer_jobs WHERE job_id=?",
        (job_id,),
    ).fetchone()
    r.ensure(row is not None, "buyer has not pinned that job")
    job_raw, source_sha, key_sha, pinned_at, accept_by = row
    j = r.parse(job_raw)
    s, a, k, e = [
        exact_bytes(source),
        exact_bytes(artifact),
        exact_bytes(public_key, 4096),
        exact_bytes(receipt),
    ]
    r.ensure(r.digest(s) == source_sha, "delivered source differs from buyer pin")
    envelope = r.parse(e)
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        snap = [d / name for name in ("source.json", "artifact.json", "verifier.pub")]
        for path, raw in zip(snap, (s, a, k)):
            path.write_bytes(raw)
        r.ensure(
            r.public_fingerprint(snap[2]) == key_sha,
            "delivered signer differs from buyer pin",
        )
        result = r.verify(j, snap[0], snap[1], envelope, snap[2])
    issued = envelope["payload"]["verified_at"]
    r.ensure(pinned_at < issued <= accept_by, "receipt outside buyer acceptance window")
    identity = r.digest(r.canon(envelope))
    artifact_sha = r.digest(a)
    with db:
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute(
            "SELECT receipt_sha, artifact_sha, output FROM buyer_acceptances WHERE job_id=?",
            (job_id,),
        ).fetchone()
        if prior:
            r.ensure(
                prior[:2] == (identity, artifact_sha),
                "different receipt or artifact already accepted",
            )
            return dict(json.loads(prior[2]), replay=True)
        now = int(time.time())
        r.ensure(now <= accept_by, "buyer acceptance window has closed")
        out = {
            "status": "accepted",
            "job_id": job_id,
            "receipt_sha256": identity,
            "artifact_sha256": artifact_sha,
            "accepted_at": now,
            "replay": False,
            "checks": result["checks"],
        }
        db.execute(
            "INSERT INTO buyer_acceptances VALUES (?,?,?,?)",
            (job_id, identity, artifact_sha, r.canon(out).decode()),
        )
        return out


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, required=True)
    sub = p.add_subparsers(dest="cmd", required=True)
    pp, ap = sub.add_parser("pin"), sub.add_parser("accept")
    for cmd in (pp, ap):
        cmd.add_argument("--source", type=Path, required=True)
        cmd.add_argument("--public-key", type=Path, required=True)
    pp.add_argument("--job", type=Path, required=True)
    pp.add_argument("--accept-by", type=int, required=True, help="UTC Unix seconds")
    ap.add_argument("--job-id", required=True)
    ap.add_argument("--artifact", type=Path, required=True)
    ap.add_argument("--receipt", type=Path, required=True)
    a = p.parse_args()
    try:
        with closing(open_db(a.db)) as db:
            out = (
                pin(db, a.job, a.source, a.public_key, a.accept_by)
                if a.cmd == "pin"
                else accept(db, a.job_id, a.source, a.artifact, a.public_key, a.receipt)
            )
    except (ValueError, OSError, sqlite3.Error) as ex:
        print(json.dumps({"status": "rejected", "reason": str(ex)}))
        return 2
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
