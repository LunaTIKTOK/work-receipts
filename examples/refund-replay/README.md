# Can you verify the refund without the agent?

A buyer keeps the synthetic C$80 cases. The agent supplies a receipt. The buyer independently recomputes the decisions and rejects a receipt that disagrees. No platform, account, dependency, API, or network connection is needed.

Run from this directory with Python 3.10+:

```sh
python -B refund_replay.py buyer_cases.json sample_receipt.json
python -B -m unittest -v
```

The demo distinguishes an unsupported “refunded” claim, a pending operation, an already-completed refund, a mismatched amount, and a provider success followed by a caller timeout. It marks a second mock provider operation for review. It never authorizes or issues a refund.

The buyer must keep their own trusted copy of the input suite and use it for replay. This example checks a receipt against that suite; it does not authenticate provider data, certify a real refund, test concurrency, or integrate with a payment system. In a real read-only pilot, the buyer would supply approved, independently sourced evidence with a documented link to the original operation.
