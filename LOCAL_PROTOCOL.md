# Petit Lapin private Work Receipt trial endpoint

This runs locally, not on the internet. One invited credential can obtain one signed receipt for a fixed synthetic inventory fixture. It cannot submit a URL/file/upload, call a model/tool, invoke Dot, execute a payment, use a wallet or release escrow. No real parties, identities, customer records or funds are involved.

## Run locally

Requires Python 3.10+ and OpenSSL 3.x. No package install.

    python -B -m unittest -v test_trial
    d="$(mktemp -d)/fixture"
    python -B trial.py init --state "$d"
    python -B trial.py invite --state "$d" --operator synthetic-tester
    python -B trial.py serve --state "$d"

The invite command prints a fresh secret **once** to its operator. Treat it as a disposable localhost-only credential; do not paste real credentials or publish the output. Both the fixture and invite expire after an hour. No background process is left running after tests. A manually started server prints its exact loopback URL and runs until Ctrl-C.

On the same machine, use the local URL it printed and securely set the disposable INVITE for your shell:

    T=http://127.0.0.1:REPLACE_WITH_PRINTED_PORT
    curl -sS "$T/v1/manifest"
    curl -sS "$T/v1/verifier-key"
    curl -sS "$T/v1/trial" \
      -H "Authorization: Bearer $INVITE" -H 'Content-Type: application/json' \
      -d '{"fixture":"correct","idempotency_key":"client0001"}'

The public-to-localhost metadata contract is GET /v1/manifest. It specifies exact JSON fields, a 512-byte body cap, response codes, the verifier Ed25519 SPKI fingerprint, and fixed public synthetic files. GET /v1/job, /v1/source, /v1/artifact/correct, and /v1/verifier-key are the only successful report/key reads apart from the two built-in negative artifacts.

### Receipt verification

Download the fixed synthetic files to a fresh private directory and save the receipt envelope from the response field named receipt to receipt.json. Compare both the buyer's pinned job and the public key fingerprint to an independently trusted copy first. A key served by the same endpoint that issued the receipt is not independent trust. Then run:

    python -B receipts.py verify --job job.json --source source.json --artifact artifact.json \
      --public-key verifier.pub --receipt receipt.json

The verifier checks the signature, policy/version and scope, exact source/artifact digest, requested period, report numbers, and the count it independently recomputes. It says nothing about upstream truth, real buyer agreement, legal completion, payout authorization, or receipt signer identity beyond the pinned key.

### Contract and limits

POST accepts only a fixture enum and one short idempotency key. wrong-period and wrong-total are predetermined negative fixtures, 422, no receipt and no quota use. Malformed/oversized inputs fail before trial use. A successful request is stored with a digest and its response in one SQLite write transaction. An exact repeat with the same credential is safe, including after a timeout and process restart while the credential remains valid; any different valid request under that spent credential is 409. Invitation tokens are high-entropy and stored only as SHA-256; per-operator labels and invite limits are local issuance policy, not user identity. The signed receipt is not bound to a person's identity or evidence that multiple operators are distinct. Override timing is only a local test fault.

The service binds to 127.0.0.1; no production deployment, TLS, authenticated issuer management, distributed abuse protection, key rotation, customer intake or uptime promises. No public action grants were added. An authorized public release would require an independently reviewable threat model, operator authentication/revocation, dedicated test signing custody, proper HTTPS transport and lifecycle controls, telemetry/quotas, external test device verification and explicit approval. Do not expose this development server via a tunnel.
