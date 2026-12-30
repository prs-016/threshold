//! THRESHOLD funding program.
//!
//! A funding round is opened for one reef region with a target, a deadline,
//! a list of charity wallets and a three-way milestone split. Contributions
//! are recorded on chain (the money itself is collected off chain, e.g. by
//! card); once the target is met the authority releases the tranches in
//! order, filing a progress report before each tranche after the first, and
//! finally records before/after impact scores.
//!
//! All the rules live in [`logic`] as plain functions so they can be unit
//! tested without a validator.

use anchor_lang::prelude::*;

pub mod logic;

use logic::{MAX_CHARITIES, MAX_REGION_ID_LEN, MAX_REPORT_HASH_LEN, TRANCHE_COUNT};

// Placeholder id. Run `anchor keys sync` before your first deploy so this
// matches target/deploy/threshold_fund-keypair.json (see README.md).
declare_id!("Fg6PaFpoGXkYsidMpWxTWqkZUNkqYt6M8oR9P4K6qS11");

pub const ROUND_SEED: &[u8] = b"round";
pub const CONTRIBUTION_SEED: &[u8] = b"contribution";

#[program]
pub mod threshold_fund {
    use super::*;

    pub fn initialize_round(
        ctx: Context<InitializeRound>,
        round_id: u64,
        region_id: String,
        target_amount: u64,
        deadline: i64,
        charity_wallets: Vec<Pubkey>,
        tranche_percentages: [u8; 3],
    ) -> Result<()> {
        let now = Clock::get()?.unix_timestamp;
        logic::validate_round_params(
            &region_id,
            target_amount,
            deadline,
            now,
            &charity_wallets,
            &tranche_percentages,
        )?;

        let round = &mut ctx.accounts.funding_round;
        round.bump = ctx.bumps.funding_round;
        round.round_id = round_id;
        round.region_id = region_id;
        round.authority = ctx.accounts.authority.key();
        round.target_amount = target_amount;
        round.raised_amount = 0;
        round.deadline = deadline;
        round.status = RoundStatus::Open;
        round.charity_wallets = charity_wallets;
        round.tranche_percentages = tranche_percentages;
        round.tranche_released = [false; TRANCHE_COUNT];
        round.progress_report_hash = None;
        round.pre_score = None;
        round.post_score = None;
        round.progress_reports = 0;

        emit!(RoundInitialized {
            round: round.key(),
            round_id,
            region_id: round.region_id.clone(),
            target_amount,
            deadline,
        });
        Ok(())
    }

    pub fn record_contribution(
        ctx: Context<RecordContribution>,
        contribution_id: u64,
        amount: u64,
        donor_hash: [u8; 32],
    ) -> Result<()> {
        let now = Clock::get()?.unix_timestamp;
        let round = &mut ctx.accounts.funding_round;
        logic::check_contribution(round.status, now, round.deadline, amount)?;

        let (raised, status) =
            logic::apply_contribution(round.raised_amount, amount, round.target_amount)?;
        round.raised_amount = raised;
        round.status = status;

        let contribution = &mut ctx.accounts.contribution;
        contribution.bump = ctx.bumps.contribution;
        contribution.contribution_id = contribution_id;
        contribution.round = round.key();
        contribution.amount = amount;
        contribution.donor_hash = donor_hash;
        contribution.timestamp = now;

        emit!(ContributionRecorded {
            round: round.key(),
            contribution_id,
            amount,
            raised_amount: raised,
            funded: status == RoundStatus::Funded,
        });
        Ok(())
    }

    pub fn submit_progress_report(
        ctx: Context<SubmitProgressReport>,
        progress_report_hash: String,
    ) -> Result<()> {
        let round = &mut ctx.accounts.funding_round;
        logic::check_progress_report(
            round.status,
            &round.tranche_released,
            round.progress_reports,
            &progress_report_hash,
        )?;

        round.progress_reports = round
            .progress_reports
            .checked_add(1)
            .ok_or(ErrorCode::ArithmeticOverflow)?;
        round.progress_report_hash = Some(progress_report_hash.clone());

        emit!(ProgressReportSubmitted {
            round: round.key(),
            report_number: round.progress_reports,
            progress_report_hash,
        });
        Ok(())
    }

    pub fn disburse_tranche(ctx: Context<DisburseTranche>, tranche_index: u8) -> Result<()> {
        let round = &mut ctx.accounts.funding_round;
        logic::check_disbursement(
            round.status,
            &round.tranche_released,
            tranche_index,
            round.progress_reports,
        )?;
        let amount = logic::tranche_amount(
            round.raised_amount,
            &round.tranche_percentages,
            tranche_index,
        )?;

        round.tranche_released[tranche_index as usize] = true;
        round.status = logic::status_after_disbursement(tranche_index);

        emit!(TrancheDisbursed {
            round: round.key(),
            tranche_index,
            amount,
            status: round.status,
        });
        Ok(())
    }

    pub fn record_impact(ctx: Context<RecordImpact>, pre_score: u8, post_score: u8) -> Result<()> {
        let round = &mut ctx.accounts.funding_round;
        logic::check_impact(&round.tranche_released, pre_score, post_score)?;
        round.pre_score = Some(pre_score);
        round.post_score = Some(post_score);

        emit!(ImpactRecorded {
            round: round.key(),
            pre_score,
            post_score,
        });
        Ok(())
    }
}

#[derive(Accounts)]
#[instruction(round_id: u64)]
pub struct InitializeRound<'info> {
    #[account(
        init,
        payer = authority,
        space = 8 + FundingRound::INIT_SPACE,
        seeds = [ROUND_SEED, authority.key().as_ref(), &round_id.to_le_bytes()],
        bump
    )]
    pub funding_round: Account<'info, FundingRound>,
    #[account(mut)]
    pub authority: Signer<'info>,
    pub system_program: Program<'info, System>,
}

#[derive(Accounts)]
#[instruction(contribution_id: u64)]
pub struct RecordContribution<'info> {
    #[account(
        mut,
        has_one = authority,
        seeds = [ROUND_SEED, authority.key().as_ref(), &funding_round.round_id.to_le_bytes()],
        bump = funding_round.bump
    )]
    pub funding_round: Account<'info, FundingRound>,
    #[account(mut)]
    pub authority: Signer<'info>,
    #[account(
        init,
        payer = authority,
        space = 8 + Contribution::INIT_SPACE,
        seeds = [
            CONTRIBUTION_SEED,
            funding_round.key().as_ref(),
            &contribution_id.to_le_bytes()
        ],
        bump
    )]
    pub contribution: Account<'info, Contribution>,
    pub system_program: Program<'info, System>,
}

#[derive(Accounts)]
pub struct SubmitProgressReport<'info> {
    #[account(mut, has_one = authority)]
    pub funding_round: Account<'info, FundingRound>,
    pub authority: Signer<'info>,
}

#[derive(Accounts)]
pub struct DisburseTranche<'info> {
    #[account(mut, has_one = authority)]
    pub funding_round: Account<'info, FundingRound>,
    pub authority: Signer<'info>,
}

#[derive(Accounts)]
pub struct RecordImpact<'info> {
    #[account(mut, has_one = authority)]
    pub funding_round: Account<'info, FundingRound>,
    pub authority: Signer<'info>,
}

/// Field order is unchanged from v0.1 for the shared prefix; `progress_reports`
/// is appended at the end. Space is derived by `InitSpace`.
#[account]
#[derive(InitSpace)]
pub struct FundingRound {
    pub bump: u8,
    pub round_id: u64,
    #[max_len(MAX_REGION_ID_LEN)]
    pub region_id: String,
    pub authority: Pubkey,
    pub target_amount: u64,
    pub raised_amount: u64,
    pub deadline: i64,
    pub status: RoundStatus,
    #[max_len(MAX_CHARITIES)]
    pub charity_wallets: Vec<Pubkey>,
    pub tranche_percentages: [u8; 3],
    pub tranche_released: [bool; 3],
    #[max_len(MAX_REPORT_HASH_LEN)]
    pub progress_report_hash: Option<String>,
    pub pre_score: Option<u8>,
    pub post_score: Option<u8>,
    /// Number of progress reports filed (one allowed per released tranche).
    pub progress_reports: u8,
}

#[account]
#[derive(InitSpace)]
pub struct Contribution {
    pub bump: u8,
    pub contribution_id: u64,
    pub round: Pubkey,
    pub amount: u64,
    pub donor_hash: [u8; 32],
    pub timestamp: i64,
}

#[derive(AnchorSerialize, AnchorDeserialize, Clone, Copy, Debug, PartialEq, Eq, InitSpace)]
pub enum RoundStatus {
    Open,
    Funded,
    Deploying,
    Closed,
}

#[event]
pub struct RoundInitialized {
    pub round: Pubkey,
    pub round_id: u64,
    pub region_id: String,
    pub target_amount: u64,
    pub deadline: i64,
}

#[event]
pub struct ContributionRecorded {
    pub round: Pubkey,
    pub contribution_id: u64,
    pub amount: u64,
    pub raised_amount: u64,
    pub funded: bool,
}

#[event]
pub struct ProgressReportSubmitted {
    pub round: Pubkey,
    pub report_number: u8,
    pub progress_report_hash: String,
}

#[event]
pub struct TrancheDisbursed {
    pub round: Pubkey,
    pub tranche_index: u8,
    pub amount: u64,
    pub status: RoundStatus,
}

#[event]
pub struct ImpactRecorded {
    pub round: Pubkey,
    pub pre_score: u8,
    pub post_score: u8,
}

/// Error codes start at 6000 (Anchor's custom error offset). The first ten
/// keep their v0.1 numbering; new codes are appended.
#[error_code]
#[derive(PartialEq, Eq)]
pub enum ErrorCode {
    #[msg("Invalid tranche index.")]
    InvalidTranche,
    #[msg("Tranche already released.")]
    TrancheAlreadyReleased,
    #[msg("A progress report is required before this tranche can be released.")]
    MissingProgressReport,
    #[msg("The progress report hash must be 1-64 ASCII letters or digits.")]
    InvalidProgressReportHash,
    #[msg("Tranche percentages must be three positive values that sum to 100.")]
    InvalidTrancheConfiguration,
    #[msg("The contribution amount must be greater than zero.")]
    InvalidAmount,
    #[msg("Arithmetic overflow while updating balances.")]
    ArithmeticOverflow,
    #[msg("This round is already closed.")]
    RoundClosed,
    #[msg("The region id exceeds the supported length.")]
    RegionIdTooLong,
    #[msg("Too many charity wallets were provided.")]
    TooManyCharities,
    #[msg("The region id must not be empty.")]
    RegionIdEmpty,
    #[msg("The region id may only contain letters, digits, '_' and '-'.")]
    RegionIdInvalidChars,
    #[msg("The target amount must be greater than zero.")]
    InvalidTargetAmount,
    #[msg("The deadline must be in the future.")]
    DeadlineInPast,
    #[msg("The deadline is too far in the future (max 366 days).")]
    DeadlineTooFar,
    #[msg("At least one charity wallet is required.")]
    NoCharities,
    #[msg("Charity wallets must not repeat.")]
    DuplicateCharityWallet,
    #[msg("The default public key is not a valid charity wallet.")]
    InvalidCharityWallet,
    #[msg("This round is not accepting contributions.")]
    RoundNotOpen,
    #[msg("The round's deadline has passed.")]
    RoundExpired,
    #[msg("Tranches must be released in order.")]
    TrancheOutOfOrder,
    #[msg("The round must be fully funded before the first tranche.")]
    RoundNotFunded,
    #[msg("The round is not in the deploying stage.")]
    RoundNotDeploying,
    #[msg("A progress report was already filed for the latest tranche.")]
    ProgressReportAlreadySubmitted,
    #[msg("Impact scores must be between 0 and 100.")]
    InvalidImpactScore,
    #[msg("Impact can only be recorded after a tranche has been released.")]
    NoTrancheReleased,
}

#[cfg(test)]
mod space_tests {
    use super::*;

    #[test]
    fn account_sizes_match_layout() {
        // bump + round_id + region_id(4+32) + authority + target + raised + deadline
        // + status + charities(4+8*32) + percentages + released
        // + report hash(1+4+64) + pre/post score(2+2) + progress_reports
        assert_eq!(FundingRound::INIT_SPACE, 442);
        // bump + id + round + amount + donor_hash + timestamp
        assert_eq!(Contribution::INIT_SPACE, 89);
    }

    #[test]
    fn error_codes_keep_v0_1_numbering() {
        let code = |e: ErrorCode| u32::from(e);
        assert_eq!(code(ErrorCode::InvalidTranche), 6000);
        assert_eq!(code(ErrorCode::TooManyCharities), 6009);
        assert_eq!(code(ErrorCode::NoTrancheReleased), 6025);
    }
}
