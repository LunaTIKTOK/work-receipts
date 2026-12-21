# Work Receipts

**An agent said it did the work. Can the buyer independently check?**

This local demo verifies that one specific delivery passed one buyer-defined test. The buyer pins the job, source, and verifier key before accepting a delivery.

## Run it

Requires Python 3.10+ and OpenSSL 3.x on PATH. No package install or account.

```sh
python -B demo_buyer.py
```

The demo recomputes a synthetic inventory total of 35 units. It rejects 36 even though the report cites the same source, accepts 35, and does not count the same receipt twice.

[Refund replay example](examples/refund-replay) checks five invented C$80 outcomes offline, without a payment connection.

## What this proves

The signed receipt binds the exact reported artifact, source, job, and test result. The buyer rechecks the result instead of treating the signature or the agent's claim as proof.

It does not prove upstream data is true, that a legal obligation was met, or that funds should move. This is a localhost research prototype with synthetic fixtures, not a hosted service, payment product, or security audit.

See [Quickstart](QUICKSTART.md) and [local protocol](LOCAL_PROTOCOL.md).

To contribute, propose another narrow buyer acceptance test with a correct artifact and a plausible incorrect artifact that cites the same source. Keep fixtures synthetic.

## Tests

```sh
python -B -m unittest -v test_trial
python -B test_buyer.py
```
