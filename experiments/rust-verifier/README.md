# Rust inventory check pilot

A small, dependency-free Rust implementation of the inventory decision used by
the buyer-side verifier. It recomputes the total from validated rows for the
requested period, then returns pass, pending or rejection. It has no network
client, storage, signing or settlement capability.

```sh
cd experiments/rust-verifier
cargo fmt --check
cargo test --offline --locked
python3 check_parity.py
```

The parity driver runs the same synthetic facts through the existing Python
`receipts.independently` function and the Rust evaluator. It compares verdicts,
counts and sums, including stale/future timestamps and the 100-row bound.

This is **not** a replacement for the receipt verifier. Schema parsing, period
selection, buyer pins, exact artifact binding, signature verification and buyer
acceptance remain in Python. The line adapter is only for local fixtures, not
untrusted input. No speedup, deployment, or formal proof is claimed.
