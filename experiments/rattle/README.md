# Work Receipts × Rattle feasibility sketch

Status: draft Rattle and AnTT source only; no Rattle compilation or proof has run. The Python reference loop checks the intended decision logic, not the Rattle language, frontend, compiler, or proof.

The first narrow rule accepts only when (1) the caller has independently accepted the evidence, (2) the caller has verified the delivery matches the job, and (3) the reported total equals the independently computed total. The 8-bit inputs are deliberate prototype limits, not the public Work Receipts contract or a production interface. An invalid flag fails closed. The gate does not parse, authenticate, recompute the input from source rows, or validate the supplied flags. A caller that lies about either flag invalidates its interpretation; a proof of the gate would not fix that.

The branch runs a bounded experiment on a free, disposable GitHub runner. It pins Anthropic source and checks the SHA-256 of a community-built compiler against matching community bootstrap reports. This is not an official Anthropic binary and is not a production trust decision. A normal verified build, without skipped proofs, is the only passing proof result. Compare the run status before citing this work. Do not claim a verified result via --unproved. Once the build passes, test 35/36, wrong job, absent evidence, and differential parity with current Work Receipts before integrating. Keep A2A/MCP networking, signed-receipt libraries, and SQLite outside this first port. No repo, production system, hosted API, or payment path was changed.

Upstream: https://github.com/anthropics/rattle/tree/main/rattle
