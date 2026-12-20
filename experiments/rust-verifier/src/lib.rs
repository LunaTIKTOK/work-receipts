//! Deterministic inventory acceptance, after upstream JSON and pin verification.
//! This crate has no authority to accept a receipt or release payment.

#[derive(Clone, Copy, Debug)]
pub struct Evidence<'a> {
    pub issued_at: u64,
    pub checked_at: u64,
    pub published_at: u64,
    pub generated_at: u64,
    pub max_source_age: u64,
    pub rows_in_period: &'a [u64],
    pub claimed: u64,
    pub tolerance: u64,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Verdict {
    Passed { count: usize, expected: u64 },
    InvalidInput,
    PendingFreshness,
    RejectedTimestamp,
    PendingRows,
    RejectedTotal,
}

pub fn check(evidence: Evidence<'_>) -> Verdict {
    use Verdict::*;
    const MAX_TIME: u64 = 100_000_000_000;
    const MAX_UNITS: u64 = 100_000_000;
    let e = evidence;
    if !(1..=MAX_TIME).contains(&e.issued_at)
        || !(1..=MAX_TIME).contains(&e.published_at)
        || !(1..=MAX_TIME).contains(&e.generated_at)
        || !(1..=86_400).contains(&e.max_source_age)
        || e.tolerance > 1
        || e.claimed > MAX_UNITS
        || e.rows_in_period.len() > 100
        || e.rows_in_period.iter().any(|&units| units > MAX_UNITS)
    {
        return InvalidInput;
    }

    if e.issued_at > e.checked_at
        || !matches!(e.checked_at.checked_sub(e.published_at), Some(age) if age <= e.max_source_age)
    {
        return PendingFreshness;
    }
    if !(e.issued_at..=e.checked_at).contains(&e.generated_at) {
        return RejectedTimestamp;
    }
    if e.rows_in_period.is_empty() {
        return PendingRows;
    }

    // Source bounds above cap the total at 10 billion, well inside u64.
    let expected: u64 = e.rows_in_period.iter().sum();
    if e.claimed.abs_diff(expected) > e.tolerance {
        return RejectedTotal;
    }
    Passed {
        count: e.rows_in_period.len(),
        expected,
    }
}
