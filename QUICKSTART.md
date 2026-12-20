# Petit Lapin Work Receipts: buyer verification v0.2

The buyer can verify a completed task without calling the agent or trusting its
claim of completion. The issuer and buyer keep separate ledgers.

**Try it:** open a terminal in this release folder, and run:

    python -B demo_buyer.py

The walkthrough has one synthetic inventory report (35 units). It rejects a report
for 36 units that cites the same source, then verifies the signed receipt and
recomputes the correct total. Replaying the receipt does not count twice. The
demo starts and closes a temporary localhost service, stores nothing permanently,
and never contacts an external service. Requires Python 3.10+ and OpenSSL 3.x on
PATH (use `python3` if needed). The regression commands are:

    python -B -m unittest -v test_trial
    python -B test_buyer.py

## Buyer CLI

Before assigning a job, obtain the verifier public key and the source independently,
review the job, and record it in a separate buyer-controlled SQLite file:

    python -B buyer.py --db buyer.sqlite pin --job job.json --source source.json --public-key verifier.pub --accept-by UNIX_SECONDS

The deadline must be at most one day after job issue. This is a same-second-resolution
prototype: issue the receipt at least one second after pinning. In the demo one
local clock is used. After delivery:

    python -B buyer.py --db buyer.sqlite accept --job-id inventory-001 --source source.json --artifact artifact.json --public-key verifier.pub --receipt receipt.json

A success returns `status: accepted`, the result of the actual test, and receipt
and artifact fingerprints. A replay returns `replay: true`. A failure exits 2
without creating an acceptance. For HTTP interoperability, save the response's
`receipt` field as the receipt file, not the whole response. See LOCAL_PROTOCOL.md for
the earlier producer setup and format.

## Boundaries

The buyer ledger is local, not escrow or a payment authorization. It prevents a
second acceptance in that ledger, not globally. This proves compliance with
one pinned structured test against exact bytes; it does not prove upstream data
is true, the signer represents a real buyer, or a real invoice should be paid.
The synthetic demonstration creates its own disposable signer. In a real pilot
the buyer must independently establish the key, source, and acceptance terms.
No private keys, real customer data, or state files are in this release. Existing hosted
discovery and invitation policy are unchanged; v0.2 is delivered as an offline
buyer tool and was tested against the bundled localhost producer.
