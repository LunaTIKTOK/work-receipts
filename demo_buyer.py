"""Show a buyer independently checking an inventory report on localhost."""

import json
import tempfile
import threading
import time
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

import buyer
import receipts
import trial


@contextmanager
def local_producer(state):
    """Run a synthetic producer without consulting environment proxies."""
    with trial.BoundServer(("127.0.0.1", 0), trial.Handler) as server:
        server.state = state
        server.reply_delay = 0
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join(timeout=2)


def deliver(state, invite, inbox):
    """Save the receipt and both candidate reports as the buyer received them."""
    http = build_opener(ProxyHandler({}))
    receipt = inbox / "receipt.json"
    correct = inbox / "artifact.json"
    wrong = inbox / "wrong-value.json"
    with local_producer(state) as base:
        request = Request(
            f"{base}/v1/trial",
            data=b'{"fixture":"correct","idempotency_key":"local_demo_1"}',
            headers={
                "Authorization": f"Bearer {invite}",
                "Content-Type": "application/json",
            },
        )
        with http.open(request, timeout=5) as response:
            receipt.write_bytes(receipts.canon(json.load(response)["receipt"]))
        for fixture, destination in (("correct", correct), ("wrong-total", wrong)):
            with http.open(f"{base}/v1/artifact/{fixture}", timeout=5) as response:
                destination.write_bytes(response.read())
    return receipt, correct, wrong


def main():
    print("Synthetic demo. No external network, accounts or payments.")
    with tempfile.TemporaryDirectory() as tmp:
        inbox = Path(tmp)
        producer = inbox / "producer"
        trial.initialize(producer)
        invite = trial.issue(producer, "synthetic-buyer")["token"]
        source = inbox / "buyer-source.json"
        signer = inbox / "buyer-signer.pem"
        source.write_bytes((producer / "source.json").read_bytes())
        signer.write_bytes((producer / "verifier.pub").read_bytes())

        with closing(buyer.open_db(inbox / "buyer.sqlite")) as ledger:
            pin = buyer.pin(
                ledger, producer / "job.json", source, signer, int(time.time()) + 120
            )
            job_id = pin["job_id"]
            print("1. Buyer locked the test, source and signer before delivery.")

            # The acceptance rule uses whole seconds and requires a later receipt.
            pinned_at = ledger.execute(
                "SELECT pinned_at FROM buyer_jobs WHERE job_id=?", (job_id,)
            ).fetchone()[0]
            time.sleep(max(0, pinned_at + 1.05 - time.time()))
            receipt, correct, wrong = deliver(producer, invite, inbox)

            try:
                buyer.accept(ledger, job_id, source, wrong, signer, receipt)
            except ValueError as error:
                if "independently recomputed total" not in str(error):
                    raise
                print("2. Rejected 36 units with the same source reference:", error)
            else:
                raise RuntimeError("wrong artifact was accepted")

            result = buyer.accept(ledger, job_id, source, correct, signer, receipt)
            replay = buyer.accept(ledger, job_id, source, correct, signer, receipt)
            if (
                not replay["replay"]
                or replay["receipt_sha256"] != result["receipt_sha256"]
            ):
                raise RuntimeError("unexpected replay result")
            print(
                "3. Verified receipt and independently calculated",
                result["checks"]["expected_units"],
                "units.",
            )
            print(
                "4. Replaying the receipt returned the same acceptance; no second acceptance."
            )
            print("Receipt SHA-256:", result["receipt_sha256"])


if __name__ == "__main__":
    main()
