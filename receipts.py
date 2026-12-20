"""Work Receipts v0.1. Synthetic quantities, signed evidence only, never handles money."""

import argparse
import base64
import hashlib
import json
import re
import sqlite3
import subprocess
import tempfile
import time
from datetime import date
from pathlib import Path

MAX = 65536
VERSION = "inventory-period-sum/1"
DOMAIN = b"PetitLapin:work-receipt:1\0"
SOURCE_NAME = "fixture://inventory/stock-count"
FIELDS_JOB = set(
    "job_id check source_name source_sha256 period unit max_abs_error max_source_age_s issued_at verifier_sha256".split()
)
FIELDS_REPORT = set(
    "schema source_name source_sha256 period unit claimed_units generated_at".split()
)
FIELDS_RECEIPT = set(
    "schema status job_id job_sha256 check artifact_sha256 source_sha256 verified_at verifier_sha256 criteria".split()
)
HEX = r"[a-f0-9]{64}"
ED_PREFIX = bytes.fromhex("302a300506032b6570032100")


class Pending(ValueError):
    pass


def fail(msg):
    raise ValueError(msg)


def ensure(condition, msg):
    if not condition:
        fail(msg)


def canon(obj):
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def pairs(parts):
    d = {}
    for k, v in parts:
        ensure(k not in d, "duplicate JSON key")
        d[k] = v
    return d


def parse(raw):
    ensure(len(raw) <= MAX, "input exceeds fixture size limit")
    try:
        return json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=pairs,
            parse_float=lambda _: fail("non-integer JSON number"),
            parse_constant=lambda _: fail("non-finite JSON number"),
        )
    except (UnicodeError, json.JSONDecodeError, RecursionError) as e:
        raise ValueError("invalid JSON") from e


def load(path):
    with path.open("rb") as f:
        raw = f.read(MAX + 1)
    return raw, parse(raw)


def object_shape(x, fields, context):
    ensure(type(x) is dict and set(x) == fields, context + " fields invalid")


def integer(x, lo=0, hi=10**8):
    return type(x) is int and lo <= x <= hi


def day(x):
    if type(x) is not str or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", x):
        return False
    try:
        return date.fromisoformat(x).isoformat() == x
    except ValueError:
        return False


def sha_field(x):
    return type(x) is str and bool(re.fullmatch(HEX, x))


def openssl(args, input=None, required=True):
    r = subprocess.run(
        ["openssl", *map(str, args)], input=input, capture_output=True, timeout=10
    )
    if required:
        ensure(r.returncode == 0, "OpenSSL operation failed")
    return r


def public_fingerprint(key, private=False):
    args = ["pkey", "-in", key, "-pubout", "-outform", "DER"]
    if not private:
        args.insert(1, "-pubin")
    raw = openssl(args).stdout
    ensure(len(raw) == 44 and raw.startswith(ED_PREFIX), "verifier key must be Ed25519")
    return digest(raw)


def sign_or_verify(payload, key, signature=None):
    # OpenSSL Ed25519 one-shot expects a regular file for a known input length.
    with tempfile.TemporaryDirectory(prefix="work-receipt-") as d:
        d = Path(d)
        message = d / "msg"
        message.write_bytes(DOMAIN + canon(payload))
        if signature is None:
            return openssl(
                ["pkeyutl", "-sign", "-rawin", "-inkey", key, "-in", message]
            ).stdout
        sig = d / "sig"
        sig.write_bytes(signature)
        return (
            openssl(
                [
                    "pkeyutl",
                    "-verify",
                    "-rawin",
                    "-pubin",
                    "-inkey",
                    key,
                    "-in",
                    message,
                    "-sigfile",
                    sig,
                ],
                required=False,
            ).returncode
            == 0
        )


def checked_job(j):
    object_shape(j, FIELDS_JOB, "job")
    ensure(j["check"] == VERSION, "unknown acceptance check version")
    ensure(
        type(j["job_id"]) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", j["job_id"]),
        "invalid job ID",
    )
    ensure(
        j["source_name"] == SOURCE_NAME and j["unit"] == "units" and day(j["period"]),
        "invalid job scope",
    )
    ensure(
        sha_field(j["source_sha256"]) and sha_field(j["verifier_sha256"]),
        "invalid buyer pins",
    )
    ensure(
        integer(j["max_abs_error"], 0, 1)
        and integer(j["max_source_age_s"], 1, 86400)
        and integer(j["issued_at"], 1, 10**11),
        "invalid buyer thresholds",
    )


def checked_source(s):
    object_shape(s, {"schema", "source_name", "published_at", "unit", "rows"}, "source")
    ensure(
        s["schema"] == "inventory-source/1"
        and s["source_name"] == SOURCE_NAME
        and s["unit"] == "units",
        "wrong source",
    )
    ensure(
        integer(s["published_at"], 1, 10**11)
        and type(s["rows"]) is list
        and 0 < len(s["rows"]) <= 100,
        "invalid source records",
    )
    seen = set()
    for row in s["rows"]:
        object_shape(row, {"item", "period", "units"}, "source row")
        ensure(
            type(row["item"]) is str
            and re.fullmatch(r"[a-z0-9_-]{1,32}", row["item"])
            and day(row["period"])
            and integer(row["units"]),
            "invalid source row",
        )
        ident = (row["item"], row["period"])
        ensure(ident not in seen, "duplicate source item in period")
        seen.add(ident)


def checked_report(a):
    object_shape(a, FIELDS_REPORT, "artifact")
    ensure(
        a["schema"] == "inventory-report/1"
        and a["source_name"] == SOURCE_NAME
        and sha_field(a["source_sha256"]),
        "invalid artifact schema or citation",
    )
    ensure(
        day(a["period"])
        and a["unit"] == "units"
        and integer(a["claimed_units"])
        and integer(a["generated_at"], 1, 10**11),
        "invalid artifact facts",
    )


def independently(j, source_path, artifact_path, at):
    if not source_path.is_file():
        raise Pending("pinned source unavailable")
    try:
        raw, s = load(source_path)
        if digest(raw) != j["source_sha256"]:
            raise Pending("independent source bytes do not match buyer pin")
        checked_source(s)
    except (OSError, ValueError) as e:
        raise Pending("pinned source unavailable or unverified: " + str(e)) from e
    if not (
        j["issued_at"] <= at and 0 <= at - s["published_at"] <= j["max_source_age_s"]
    ):
        raise Pending("source freshness not verified")
    if not artifact_path.is_file():
        raise Pending("seller artifact unavailable")
    ab, a = load(artifact_path)
    checked_report(a)
    ensure(
        a["source_sha256"] == j["source_sha256"]
        and a["source_name"] == j["source_name"],
        "artifact cites different input",
    )
    ensure(
        a["period"] == j["period"] and a["unit"] == j["unit"],
        "artifact period or unit does not match job",
    )
    ensure(
        j["issued_at"] <= a["generated_at"] <= at,
        "artifact timestamp outside job interval",
    )
    rows = [x for x in s["rows"] if x["period"] == j["period"]]
    if not rows:
        raise Pending("pinned source has no rows for requested period")
    actual = sum(x["units"] for x in rows)
    ensure(
        abs(a["claimed_units"] - actual) <= j["max_abs_error"],
        "reported total differs from independently recomputed total",
    )
    return digest(ab), {
        "period": j["period"],
        "unit": j["unit"],
        "observations": len(rows),
        "expected_units": actual,
        "reported_units": a["claimed_units"],
        "absolute_error_limit": j["max_abs_error"],
        "source_published_at": s["published_at"],
    }


def assess(db, j, source_path, artifact_path, private_key):
    checked_job(j)
    ensure(
        public_fingerprint(private_key, private=True) == j["verifier_sha256"],
        "verifier key does not match buyer pin",
    )
    jid = j["job_id"]
    jd = digest(canon(j))
    db.executescript("""CREATE TABLE IF NOT EXISTS jobs(
        job_id TEXT PRIMARY KEY, pin TEXT NOT NULL, artifact TEXT, receipt TEXT);
        CREATE TABLE IF NOT EXISTS decisions (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT, status TEXT, reason TEXT);""")
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT OR IGNORE INTO jobs(job_id,pin) VALUES (?,?)", (jid, jd))
        pin, accepted, body = db.execute(
            "SELECT pin,artifact,receipt FROM jobs WHERE job_id=?", (jid,)
        ).fetchone()

        def outcome(status, reason):
            db.execute(
                "INSERT INTO decisions(job_id,status,reason) VALUES (?,?,?)",
                (jid, status, reason),
            )
            return {"status": status, "reason": reason}

        if pin != jd:
            return outcome("rejected", "job pin changed")
        if accepted is not None:
            if not artifact_path.is_file():
                return outcome("pending", "seller artifact unavailable")
            raw, _ = load(artifact_path)
            if digest(raw) != accepted:
                return outcome("rejected", "different bytes after acceptance")
            db.execute(
                "INSERT INTO decisions(job_id,status,reason) VALUES (?,?,?)",
                (jid, "accepted", "idempotent replay of existing receipt"),
            )
            return {
                "status": "accepted",
                "result": "idempotent_replay",
                "receipt": json.loads(body),
            }
        at = int(time.time())
        try:
            artifact_sha, criteria = independently(j, source_path, artifact_path, at)
        except Pending as e:
            return outcome("pending", str(e))
        except ValueError as e:
            return outcome("rejected", str(e))
        payload = {
            "schema": "work-receipt/1",
            "status": "accepted",
            "job_id": jid,
            "job_sha256": jd,
            "check": VERSION,
            "artifact_sha256": artifact_sha,
            "source_sha256": j["source_sha256"],
            "verified_at": at,
            "verifier_sha256": j["verifier_sha256"],
            "criteria": criteria,
        }
        sig = base64.b64encode(sign_or_verify(payload, private_key)).decode()
        record = {"payload": payload, "signature": sig}
        db.execute(
            "UPDATE jobs SET artifact=?,receipt=? WHERE job_id=?",
            (artifact_sha, canon(record).decode(), jid),
        )
        db.execute(
            "INSERT INTO decisions(job_id,status,reason) VALUES (?,?,?)",
            (jid, "accepted", "all pinned checks passed"),
        )
        return {"status": "accepted", "result": "issued", "receipt": record}


def verify(j, source_path, artifact_path, receipt, key):
    checked_job(j)
    ensure(
        public_fingerprint(key) == j["verifier_sha256"],
        "verifier key does not match buyer pin",
    )
    object_shape(receipt, {"payload", "signature"}, "receipt envelope")
    p = receipt["payload"]
    object_shape(p, FIELDS_RECEIPT, "receipt")
    ensure(
        p["schema"] == "work-receipt/1"
        and p["status"] == "accepted"
        and p["job_id"] == j["job_id"]
        and p["job_sha256"] == digest(canon(j))
        and p["verifier_sha256"] == j["verifier_sha256"]
        and p["source_sha256"] == j["source_sha256"]
        and p["check"] == j["check"],
        "receipt is for a different job or check",
    )
    ensure(type(receipt["signature"]) is str, "invalid signature encoding")
    sig = base64.b64decode(receipt["signature"], validate=True)
    ensure(len(sig) == 64 and sign_or_verify(p, key, sig), "receipt signature invalid")
    ensure(
        integer(p["verified_at"], j["issued_at"], int(time.time())),
        "receipt timestamp invalid",
    )
    ah, criteria = independently(j, source_path, artifact_path, p["verified_at"])
    ensure(
        p["artifact_sha256"] == ah and canon(p["criteria"]) == canon(criteria),
        "artifact digest or independently verified result differs",
    )
    return {"status": "verified", "job_id": j["job_id"], "checks": criteria}


def demo(dir):
    dir.mkdir(parents=True, exist_ok=False)
    priv = dir / "verifier.key"
    pub = dir / "verifier.pub"
    openssl(["genpkey", "-algorithm", "Ed25519", "-out", priv])
    priv.chmod(0o600)
    openssl(["pkey", "-in", priv, "-pubout", "-out", pub])
    now = int(time.time())
    period = "2026-12-17"

    def write(name, ob):
        (dir / name).write_bytes(canon(ob) + b"\n")

    write(
        "source.json",
        dict(
            schema="inventory-source/1",
            source_name=SOURCE_NAME,
            unit="units",
            published_at=now,
            rows=[
                dict(item=k, period=d, units=n)
                for k, d, n in [
                    ("a", period, 10),
                    ("b", period, 25),
                    ("a", "2026-12-16", 12),
                ]
            ],
        ),
    )
    source_sha = digest((dir / "source.json").read_bytes())
    write(
        "job.json",
        dict(
            job_id="inventory-001",
            check=VERSION,
            source_name=SOURCE_NAME,
            source_sha256=source_sha,
            period=period,
            unit="units",
            max_abs_error=0,
            max_source_age_s=3600,
            issued_at=now,
            verifier_sha256=public_fingerprint(pub),
        ),
    )
    a = dict(
        schema="inventory-report/1",
        source_name=SOURCE_NAME,
        source_sha256=source_sha,
        period=period,
        unit="units",
        claimed_units=35,
        generated_at=now,
    )
    write("artifact.json", a)
    write("wrong-value.json", dict(a, claimed_units=36))
    write("wrong-period.json", dict(a, period="2026-12-16", claimed_units=12))
    return {"status": "fixture_created"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sp = parser.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("demo")
    p.add_argument("directory", type=Path)
    for name in ("assess", "verify", "baseline"):
        p = sp.add_parser(name)
        p.add_argument("--job", type=Path, required=True)
        p.add_argument("--source", type=Path, required=True)
        p.add_argument("--artifact", type=Path, required=True)
        if name == "assess":
            p.add_argument("--database", type=Path, required=True)
            p.add_argument("--private-key", type=Path, required=True)
            p.add_argument("--receipt-out", type=Path)
        if name == "verify":
            p.add_argument("--receipt", type=Path, required=True)
            p.add_argument("--public-key", type=Path, required=True)
    a = parser.parse_args()
    try:
        if a.cmd == "demo":
            result = demo(a.directory)
        else:
            _, j = load(a.job)
            if a.cmd == "assess":
                db = sqlite3.connect(a.database, timeout=8)
                try:
                    result = assess(db, j, a.source, a.artifact, a.private_key)
                finally:
                    db.close()
                if a.receipt_out and result["status"] == "accepted":
                    record = canon(result["receipt"]) + b"\n"
                    try:
                        with a.receipt_out.open("xb") as f:
                            f.write(record)
                    except FileExistsError:
                        ensure(
                            a.receipt_out.read_bytes() == record,
                            "receipt output exists with different bytes",
                        )
            elif a.cmd == "verify":
                result = verify(
                    j, a.source, a.artifact, load(a.receipt)[1], a.public_key
                )
            else:
                # Baseline intentionally verifies only schema and cited bytes, not truth of computed result.
                checked_job(j)
                raw, s = load(a.source)
                checked_source(s)
                _, r = load(a.artifact)
                checked_report(r)
                ensure(
                    digest(raw) == j["source_sha256"] == r["source_sha256"],
                    "source bytes not verified",
                )
                result = {
                    "status": "baseline_pass",
                    "checks": "schema and pinned source citation only",
                }
    except Pending as e:
        result = {"status": "pending", "reason": str(e)}
    except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError) as e:
        result = {"status": "rejected", "reason": str(e)}
    print(canon(result).decode())
    return {"pending": 3, "rejected": 2}.get(result["status"], 0)


if __name__ == "__main__":
    raise SystemExit(main())
