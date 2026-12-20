use receipt_inventory_check::{check, Evidence, Verdict};

fn sample() -> Evidence<'static> {
    Evidence {
        issued_at: 100,
        checked_at: 110,
        published_at: 100,
        generated_at: 110,
        max_source_age: 10,
        rows_in_period: &[20, 15],
        claimed: 35,
        tolerance: 0,
    }
}

#[test]
fn only_recomputed_totals_pass() {
    let mut evidence = sample();
    assert_eq!(
        check(evidence),
        Verdict::Passed {
            count: 2,
            expected: 35
        }
    );
    evidence.claimed = 36;
    assert_eq!(check(evidence), Verdict::RejectedTotal);
    evidence.tolerance = 1;
    assert_eq!(
        check(evidence),
        Verdict::Passed {
            count: 2,
            expected: 35
        }
    );
}

#[test]
fn missing_evidence_is_not_a_rejection_or_pass() {
    let mut evidence = sample();
    evidence.rows_in_period = &[];
    assert_eq!(check(evidence), Verdict::PendingRows);
    evidence.published_at = 111;
    assert_eq!(check(evidence), Verdict::PendingFreshness);
    evidence.published_at = 99;
    assert_eq!(check(evidence), Verdict::PendingFreshness);
}

#[test]
fn artifact_cannot_precede_the_job_or_postdate_the_check() {
    for time in [99, 111] {
        assert_eq!(
            check(Evidence {
                generated_at: time,
                ..sample()
            }),
            Verdict::RejectedTimestamp
        );
    }
}

#[test]
fn invalid_input_is_never_accepted() {
    for evidence in [
        Evidence {
            tolerance: 2,
            ..sample()
        },
        Evidence {
            rows_in_period: &[0; 101],
            ..sample()
        },
        Evidence {
            rows_in_period: &[100_000_001],
            ..sample()
        },
        Evidence {
            claimed: 100_000_001,
            ..sample()
        },
        Evidence {
            max_source_age: 0,
            ..sample()
        },
    ] {
        assert_eq!(check(evidence), Verdict::InvalidInput);
    }
}

#[test]
fn maximum_total_does_not_wrap() {
    let rows = [100_000_000; 100];
    assert_eq!(
        check(Evidence {
            rows_in_period: &rows,
            claimed: 100_000_000,
            ..sample()
        }),
        Verdict::RejectedTotal
    );
}
