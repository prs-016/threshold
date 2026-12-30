//! Pure validation and state-transition rules for the THRESHOLD funding program.
//!
//! Nothing in this module touches the Solana runtime (no accounts, no sysvars),
//! so every rule can be unit tested on the host with a plain `cargo test`.
//! The instruction handlers in `lib.rs` read the clock and accounts, then call
//! into these functions.

use anchor_lang::prelude::Pubkey;

use crate::{ErrorCode, RoundStatus};

/// Number of milestone tranches a round is split into.
pub const TRANCHE_COUNT: usize = 3;
/// Longest region id accepted (bytes).
pub const MAX_REGION_ID_LEN: usize = 32;
/// Most charity wallets one round can list.
pub const MAX_CHARITIES: usize = 8;
/// Longest progress-report hash accepted (a hex SHA-256 is 64 chars, a CIDv1 is ~59).
pub const MAX_REPORT_HASH_LEN: usize = 64;
/// Highest reef health / impact score.
pub const MAX_SCORE: u8 = 100;
/// Longest allowed fundraising window: 366 days, in seconds.
pub const MAX_ROUND_DURATION_SECS: i64 = 366 * 24 * 60 * 60;

pub type LogicResult<T = ()> = core::result::Result<T, ErrorCode>;

/// Region ids are short slugs such as `great_barrier_reef`.
pub fn validate_region_id(region_id: &str) -> LogicResult {
    if region_id.is_empty() {
        return Err(ErrorCode::RegionIdEmpty);
    }
    if region_id.len() > MAX_REGION_ID_LEN {
        return Err(ErrorCode::RegionIdTooLong);
    }
    if !region_id
        .bytes()
        .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
    {
        return Err(ErrorCode::RegionIdInvalidChars);
    }
    Ok(())
}

/// Tranche splits must be three positive percentages that add up to 100.
pub fn validate_tranche_percentages(percentages: &[u8; TRANCHE_COUNT]) -> LogicResult {
    if percentages.contains(&0) {
        return Err(ErrorCode::InvalidTrancheConfiguration);
    }
    let total: u16 = percentages.iter().copied().map(u16::from).sum();
    if total != 100 {
        return Err(ErrorCode::InvalidTrancheConfiguration);
    }
    Ok(())
}

/// At least one and at most `MAX_CHARITIES` wallets, no duplicates, no default key.
pub fn validate_charity_wallets(wallets: &[Pubkey]) -> LogicResult {
    if wallets.is_empty() {
        return Err(ErrorCode::NoCharities);
    }
    if wallets.len() > MAX_CHARITIES {
        return Err(ErrorCode::TooManyCharities);
    }
    for (i, w) in wallets.iter().enumerate() {
        if *w == Pubkey::default() {
            return Err(ErrorCode::InvalidCharityWallet);
        }
        if wallets[..i].contains(w) {
            return Err(ErrorCode::DuplicateCharityWallet);
        }
    }
    Ok(())
}

/// All checks for `initialize_round`. `now` is the cluster clock's unix timestamp.
pub fn validate_round_params(
    region_id: &str,
    target_amount: u64,
    deadline: i64,
    now: i64,
    charity_wallets: &[Pubkey],
    tranche_percentages: &[u8; TRANCHE_COUNT],
) -> LogicResult {
    validate_region_id(region_id)?;
    if target_amount == 0 {
        return Err(ErrorCode::InvalidTargetAmount);
    }
    if deadline <= now {
        return Err(ErrorCode::DeadlineInPast);
    }
    if deadline - now > MAX_ROUND_DURATION_SECS {
        return Err(ErrorCode::DeadlineTooFar);
    }
    validate_charity_wallets(charity_wallets)?;
    validate_tranche_percentages(tranche_percentages)?;
    Ok(())
}

/// A contribution is accepted only while the round is Open and before its deadline.
pub fn check_contribution(
    status: RoundStatus,
    now: i64,
    deadline: i64,
    amount: u64,
) -> LogicResult {
    if amount == 0 {
        return Err(ErrorCode::InvalidAmount);
    }
    if status != RoundStatus::Open {
        return Err(ErrorCode::RoundNotOpen);
    }
    if now >= deadline {
        return Err(ErrorCode::RoundExpired);
    }
    Ok(())
}

/// Returns the new raised total and the status after adding `amount`.
/// The contribution that reaches the target flips the round to Funded.
pub fn apply_contribution(
    raised: u64,
    amount: u64,
    target: u64,
) -> LogicResult<(u64, RoundStatus)> {
    let new_raised = raised
        .checked_add(amount)
        .ok_or(ErrorCode::ArithmeticOverflow)?;
    let status = if new_raised >= target {
        RoundStatus::Funded
    } else {
        RoundStatus::Open
    };
    Ok((new_raised, status))
}

/// How many tranches have been released (they are always released as a prefix).
pub fn released_count(released: &[bool; TRANCHE_COUNT]) -> u8 {
    released.iter().take_while(|&&r| r).count() as u8
}

/// Index of the next tranche that may be released, or `None` when all are out.
pub fn next_tranche(released: &[bool; TRANCHE_COUNT]) -> Option<u8> {
    let n = released_count(released);
    if (n as usize) < TRANCHE_COUNT {
        Some(n)
    } else {
        None
    }
}

/// Rules for `disburse_tranche`:
/// - the round must be Funded (first tranche) or Deploying (later tranches);
/// - tranches go out strictly in order 0, 1, 2;
/// - tranche `k >= 1` needs at least `k` progress reports on file
///   (one report after each earlier tranche).
pub fn check_disbursement(
    status: RoundStatus,
    released: &[bool; TRANCHE_COUNT],
    tranche_index: u8,
    progress_reports: u8,
) -> LogicResult {
    if tranche_index as usize >= TRANCHE_COUNT {
        return Err(ErrorCode::InvalidTranche);
    }
    if released[tranche_index as usize] {
        return Err(ErrorCode::TrancheAlreadyReleased);
    }
    let expected = next_tranche(released).ok_or(ErrorCode::TrancheAlreadyReleased)?;
    if tranche_index != expected {
        return Err(ErrorCode::TrancheOutOfOrder);
    }
    match (tranche_index, status) {
        (0, RoundStatus::Funded) => {}
        (0, _) => return Err(ErrorCode::RoundNotFunded),
        (_, RoundStatus::Deploying) => {}
        (_, _) => return Err(ErrorCode::RoundNotDeploying),
    }
    if tranche_index >= 1 && progress_reports < tranche_index {
        return Err(ErrorCode::MissingProgressReport);
    }
    Ok(())
}

/// Status once `tranche_index` has been released.
pub fn status_after_disbursement(tranche_index: u8) -> RoundStatus {
    if tranche_index as usize + 1 >= TRANCHE_COUNT {
        RoundStatus::Closed
    } else {
        RoundStatus::Deploying
    }
}

/// Amount (in the round's smallest unit) that tranche `index` represents.
/// The last tranche takes whatever is left so the tranches always add up to `raised`.
pub fn tranche_amount(
    raised: u64,
    percentages: &[u8; TRANCHE_COUNT],
    index: u8,
) -> LogicResult<u64> {
    let index = index as usize;
    if index >= TRANCHE_COUNT {
        return Err(ErrorCode::InvalidTranche);
    }
    let share = |p: u8| -> u64 { ((raised as u128) * (p as u128) / 100) as u64 };
    if index + 1 == TRANCHE_COUNT {
        let earlier: u64 = percentages[..index].iter().map(|&p| share(p)).sum();
        raised
            .checked_sub(earlier)
            .ok_or(ErrorCode::ArithmeticOverflow)
    } else {
        Ok(share(percentages[index]))
    }
}

/// Progress-report hashes are 1..=64 ASCII alphanumeric chars (hex digest or CID).
pub fn validate_report_hash(hash: &str) -> LogicResult {
    if hash.is_empty()
        || hash.len() > MAX_REPORT_HASH_LEN
        || !hash.bytes().all(|b| b.is_ascii_alphanumeric())
    {
        return Err(ErrorCode::InvalidProgressReportHash);
    }
    Ok(())
}

/// A progress report covers the work done with the tranche released before it,
/// so one report is allowed per released tranche, and only while Deploying.
pub fn check_progress_report(
    status: RoundStatus,
    released: &[bool; TRANCHE_COUNT],
    progress_reports: u8,
    hash: &str,
) -> LogicResult {
    validate_report_hash(hash)?;
    if status != RoundStatus::Deploying {
        return Err(ErrorCode::RoundNotDeploying);
    }
    if progress_reports >= released_count(released) {
        return Err(ErrorCode::ProgressReportAlreadySubmitted);
    }
    Ok(())
}

/// Impact scores are 0..=100 and can only be recorded once money has gone out.
pub fn check_impact(
    released: &[bool; TRANCHE_COUNT],
    pre_score: u8,
    post_score: u8,
) -> LogicResult {
    if pre_score > MAX_SCORE || post_score > MAX_SCORE {
        return Err(ErrorCode::InvalidImpactScore);
    }
    if released_count(released) == 0 {
        return Err(ErrorCode::NoTrancheReleased);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    const NOW: i64 = 1_800_000_000;
    const DAY: i64 = 86_400;

    fn wallets(n: usize) -> Vec<Pubkey> {
        (0..n).map(|_| Pubkey::new_unique()).collect()
    }

    fn ok_params() -> (String, u64, i64, Vec<Pubkey>, [u8; 3]) {
        (
            "great_barrier_reef".into(),
            1_000_000,
            NOW + 30 * DAY,
            wallets(2),
            [40, 30, 30],
        )
    }

    fn validate(p: &(String, u64, i64, Vec<Pubkey>, [u8; 3])) -> LogicResult {
        validate_round_params(&p.0, p.1, p.2, NOW, &p.3, &p.4)
    }

    #[test]
    fn valid_round_params_pass() {
        assert_eq!(validate(&ok_params()), Ok(()));
    }

    #[test]
    fn region_id_rules() {
        assert_eq!(validate_region_id(""), Err(ErrorCode::RegionIdEmpty));
        assert_eq!(
            validate_region_id(&"a".repeat(33)),
            Err(ErrorCode::RegionIdTooLong)
        );
        assert_eq!(validate_region_id(&"a".repeat(32)), Ok(()));
        assert_eq!(
            validate_region_id("reef id"),
            Err(ErrorCode::RegionIdInvalidChars)
        );
        assert_eq!(validate_region_id("caribbean-01"), Ok(()));
    }

    #[test]
    fn target_must_be_positive() {
        let mut p = ok_params();
        p.1 = 0;
        assert_eq!(validate(&p), Err(ErrorCode::InvalidTargetAmount));
    }

    #[test]
    fn deadline_must_be_future_and_bounded() {
        let mut p = ok_params();
        p.2 = NOW;
        assert_eq!(validate(&p), Err(ErrorCode::DeadlineInPast));
        p.2 = NOW - 1;
        assert_eq!(validate(&p), Err(ErrorCode::DeadlineInPast));
        p.2 = NOW + MAX_ROUND_DURATION_SECS + 1;
        assert_eq!(validate(&p), Err(ErrorCode::DeadlineTooFar));
        p.2 = NOW + MAX_ROUND_DURATION_SECS;
        assert_eq!(validate(&p), Ok(()));
    }

    #[test]
    fn charity_wallet_rules() {
        assert_eq!(validate_charity_wallets(&[]), Err(ErrorCode::NoCharities));
        assert_eq!(
            validate_charity_wallets(&wallets(9)),
            Err(ErrorCode::TooManyCharities)
        );
        assert_eq!(validate_charity_wallets(&wallets(8)), Ok(()));
        let w = Pubkey::new_unique();
        assert_eq!(
            validate_charity_wallets(&[w, w]),
            Err(ErrorCode::DuplicateCharityWallet)
        );
        assert_eq!(
            validate_charity_wallets(&[Pubkey::default()]),
            Err(ErrorCode::InvalidCharityWallet)
        );
    }

    #[test]
    fn tranche_percentage_rules() {
        assert_eq!(validate_tranche_percentages(&[40, 30, 30]), Ok(()));
        assert_eq!(validate_tranche_percentages(&[34, 33, 33]), Ok(()));
        assert_eq!(
            validate_tranche_percentages(&[50, 30, 30]),
            Err(ErrorCode::InvalidTrancheConfiguration)
        );
        assert_eq!(
            validate_tranche_percentages(&[100, 0, 0]),
            Err(ErrorCode::InvalidTrancheConfiguration)
        );
        // u8 values that would wrap if summed as u8 (200 + 100 + 56 = 356 = 100 mod 256)
        assert_eq!(
            validate_tranche_percentages(&[200, 100, 56]),
            Err(ErrorCode::InvalidTrancheConfiguration)
        );
    }

    #[test]
    fn contributions_only_while_open_and_before_deadline() {
        let deadline = NOW + DAY;
        assert_eq!(
            check_contribution(RoundStatus::Open, NOW, deadline, 50),
            Ok(())
        );
        assert_eq!(
            check_contribution(RoundStatus::Open, NOW, deadline, 0),
            Err(ErrorCode::InvalidAmount)
        );
        assert_eq!(
            check_contribution(RoundStatus::Open, deadline, deadline, 50),
            Err(ErrorCode::RoundExpired)
        );
        for s in [
            RoundStatus::Funded,
            RoundStatus::Deploying,
            RoundStatus::Closed,
        ] {
            assert_eq!(
                check_contribution(s, NOW, deadline, 50),
                Err(ErrorCode::RoundNotOpen)
            );
        }
    }

    #[test]
    fn reaching_target_flips_to_funded() {
        assert_eq!(
            apply_contribution(0, 400, 1000),
            Ok((400, RoundStatus::Open))
        );
        assert_eq!(
            apply_contribution(600, 400, 1000),
            Ok((1000, RoundStatus::Funded))
        );
        assert_eq!(
            apply_contribution(900, 400, 1000),
            Ok((1300, RoundStatus::Funded))
        );
        assert_eq!(
            apply_contribution(u64::MAX, 1, 1000),
            Err(ErrorCode::ArithmeticOverflow)
        );
    }

    #[test]
    fn next_tranche_tracks_prefix() {
        assert_eq!(next_tranche(&[false, false, false]), Some(0));
        assert_eq!(next_tranche(&[true, false, false]), Some(1));
        assert_eq!(next_tranche(&[true, true, false]), Some(2));
        assert_eq!(next_tranche(&[true, true, true]), None);
    }

    #[test]
    fn first_tranche_needs_funded_round() {
        let none = [false; 3];
        assert_eq!(check_disbursement(RoundStatus::Funded, &none, 0, 0), Ok(()));
        assert_eq!(
            check_disbursement(RoundStatus::Open, &none, 0, 0),
            Err(ErrorCode::RoundNotFunded)
        );
        assert_eq!(
            check_disbursement(RoundStatus::Closed, &none, 0, 0),
            Err(ErrorCode::RoundNotFunded)
        );
    }

    #[test]
    fn tranches_strictly_in_order() {
        let none = [false; 3];
        assert_eq!(
            check_disbursement(RoundStatus::Funded, &none, 1, 5),
            Err(ErrorCode::TrancheOutOfOrder)
        );
        assert_eq!(
            check_disbursement(RoundStatus::Funded, &none, 2, 5),
            Err(ErrorCode::TrancheOutOfOrder)
        );
        let one = [true, false, false];
        assert_eq!(
            check_disbursement(RoundStatus::Deploying, &one, 0, 1),
            Err(ErrorCode::TrancheAlreadyReleased)
        );
        assert_eq!(
            check_disbursement(RoundStatus::Deploying, &one, 2, 2),
            Err(ErrorCode::TrancheOutOfOrder)
        );
        assert_eq!(
            check_disbursement(RoundStatus::Deploying, &one, 3, 2),
            Err(ErrorCode::InvalidTranche)
        );
    }

    #[test]
    fn later_tranches_need_progress_reports_and_deploying() {
        let one = [true, false, false];
        assert_eq!(
            check_disbursement(RoundStatus::Deploying, &one, 1, 0),
            Err(ErrorCode::MissingProgressReport)
        );
        assert_eq!(
            check_disbursement(RoundStatus::Deploying, &one, 1, 1),
            Ok(())
        );
        assert_eq!(
            check_disbursement(RoundStatus::Funded, &one, 1, 1),
            Err(ErrorCode::RoundNotDeploying)
        );
        let two = [true, true, false];
        assert_eq!(
            check_disbursement(RoundStatus::Deploying, &two, 2, 1),
            Err(ErrorCode::MissingProgressReport)
        );
        assert_eq!(
            check_disbursement(RoundStatus::Deploying, &two, 2, 2),
            Ok(())
        );
        assert_eq!(
            check_disbursement(RoundStatus::Closed, &[true; 3], 2, 2),
            Err(ErrorCode::TrancheAlreadyReleased)
        );
    }

    #[test]
    fn status_transitions_after_disbursement() {
        assert_eq!(status_after_disbursement(0), RoundStatus::Deploying);
        assert_eq!(status_after_disbursement(1), RoundStatus::Deploying);
        assert_eq!(status_after_disbursement(2), RoundStatus::Closed);
    }

    #[test]
    fn tranche_amounts_add_up_to_raised() {
        let pct = [34, 33, 33];
        for raised in [0u64, 1, 99, 100, 1_000_001, u64::MAX] {
            let total: u128 = (0..3)
                .map(|i| tranche_amount(raised, &pct, i).unwrap() as u128)
                .sum();
            assert_eq!(total, raised as u128, "raised={raised}");
        }
        assert_eq!(tranche_amount(1000, &[40, 30, 30], 0), Ok(400));
        assert_eq!(tranche_amount(1000, &[40, 30, 30], 2), Ok(300));
        assert_eq!(
            tranche_amount(1000, &[40, 30, 30], 3),
            Err(ErrorCode::InvalidTranche)
        );
    }

    #[test]
    fn progress_report_rules() {
        let one = [true, false, false];
        let hex = "a".repeat(64);
        assert_eq!(
            check_progress_report(RoundStatus::Deploying, &one, 0, &hex),
            Ok(())
        );
        assert_eq!(
            check_progress_report(RoundStatus::Deploying, &one, 1, &hex),
            Err(ErrorCode::ProgressReportAlreadySubmitted)
        );
        assert_eq!(
            check_progress_report(RoundStatus::Funded, &[false; 3], 0, &hex),
            Err(ErrorCode::RoundNotDeploying)
        );
        assert_eq!(
            check_progress_report(RoundStatus::Deploying, &one, 0, ""),
            Err(ErrorCode::InvalidProgressReportHash)
        );
        assert_eq!(
            check_progress_report(RoundStatus::Deploying, &one, 0, &"a".repeat(65)),
            Err(ErrorCode::InvalidProgressReportHash)
        );
        assert_eq!(
            check_progress_report(RoundStatus::Deploying, &one, 0, "not a hash!"),
            Err(ErrorCode::InvalidProgressReportHash)
        );
    }

    #[test]
    fn impact_rules() {
        assert_eq!(check_impact(&[true, false, false], 40, 75), Ok(()));
        assert_eq!(
            check_impact(&[true, false, false], 101, 75),
            Err(ErrorCode::InvalidImpactScore)
        );
        assert_eq!(
            check_impact(&[true, false, false], 40, 255),
            Err(ErrorCode::InvalidImpactScore)
        );
        assert_eq!(
            check_impact(&[false; 3], 40, 75),
            Err(ErrorCode::NoTrancheReleased)
        );
    }

    #[test]
    fn full_lifecycle() {
        let target = 1_000;
        let deadline = NOW + DAY;
        let pct = [40, 30, 30];
        let mut status = RoundStatus::Open;
        let mut raised = 0;
        let mut released = [false; 3];
        let mut reports = 0u8;

        for amount in [300u64, 300, 500] {
            check_contribution(status, NOW, deadline, amount).unwrap();
            (raised, status) = apply_contribution(raised, amount, target).unwrap();
        }
        assert_eq!((raised, status), (1_100, RoundStatus::Funded));
        assert_eq!(
            check_contribution(status, NOW, deadline, 1),
            Err(ErrorCode::RoundNotOpen)
        );

        for t in 0..3u8 {
            if t > 0 {
                check_progress_report(status, &released, reports, "abc123").unwrap();
                reports += 1;
            }
            check_disbursement(status, &released, t, reports).unwrap();
            released[t as usize] = true;
            status = status_after_disbursement(t);
        }
        assert_eq!(status, RoundStatus::Closed);
        assert_eq!(released, [true; 3]);
        let paid: u64 = (0..3)
            .map(|i| tranche_amount(raised, &pct, i).unwrap())
            .sum();
        assert_eq!(paid, raised);
    }
}
