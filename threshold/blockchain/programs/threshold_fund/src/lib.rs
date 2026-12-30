//! THRESHOLD funding program.
//!
//! A funding round is opened for one reef region with a target, a deadline,
//! a list of charity wallets and a three-way milestone split. Contributions
//! are recorded on chain (the money itself is collected off chain, e.g. by
//! card); once the target is met the authority releases the tranches in
//! order, filing a progress report before each tranche after the first, and
//! finally records before/after impact scores.
//!
//! A round can also carry parametric triggers (`set_trigger`): "pay this
//! tranche of devnet USDC to this NGO wallet if metric M reaches level L".
//! The tranche sits in an SPL Token escrow owned by the trigger PDA, and the
//! oracle authority named in the trigger releases it with
//! `release_on_trigger`, passing the observed value, its date and a hash of
//! the readings used. The FundingRound account itself is unchanged.
//!
//! All the rules live in [`logic`] as plain functions so they can be unit
//! tested without a validator.

use anchor_lang::prelude::*;
use anchor_lang::solana_program::instruction::{AccountMeta, Instruction};
use anchor_lang::solana_program::program::invoke_signed;

pub mod logic;

use logic::{MAX_CHARITIES, MAX_REGION_ID_LEN, MAX_REPORT_HASH_LEN, TRANCHE_COUNT};

// Placeholder id. Run `anchor keys sync` before your first deploy so this
// matches target/deploy/threshold_fund-keypair.json (see README.md).
declare_id!("Fg6PaFpoGXkYsidMpWxTWqkZUNkqYt6M8oR9P4K6qS11");

pub const ROUND_SEED: &[u8] = b"round";
pub const CONTRIBUTION_SEED: &[u8] = b"contribution";
pub const TRIGGER_SEED: &[u8] = b"trigger";

/// Classic SPL Token program (devnet USDC is a classic SPL token).
pub const TOKEN_PROGRAM_ID: Pubkey = pubkey!("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA");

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

    /// Adds a parametric trigger to a round: when `metric_id` reaches
    /// `threshold` (fixed point, two decimals), `tranche_amount` base units of
    /// `mint` go from the trigger's escrow to `ngo_wallet`. Only the round's
    /// authority can add one; a trigger cannot be changed once set.
    #[allow(clippy::too_many_arguments)]
    pub fn set_trigger(
        ctx: Context<SetTrigger>,
        trigger_index: u8,
        metric_id: u8,
        threshold: i64,
        tranche_amount: u64,
        mint: Pubkey,
        ngo_wallet: Pubkey,
        oracle_authority: Pubkey,
    ) -> Result<()> {
        let trigger_address = ctx.accounts.trigger.key();
        logic::validate_trigger_params(
            trigger_index,
            metric_id,
            tranche_amount,
            &mint,
            &ngo_wallet,
            &oracle_authority,
            &trigger_address,
        )?;
        let now = Clock::get()?.unix_timestamp;

        let trigger = &mut ctx.accounts.trigger;
        trigger.bump = ctx.bumps.trigger;
        trigger.funding_round = ctx.accounts.funding_round.key();
        trigger.trigger_index = trigger_index;
        trigger.metric_id = metric_id;
        trigger.threshold = threshold;
        trigger.tranche_amount = tranche_amount;
        trigger.mint = mint;
        trigger.ngo_wallet = ngo_wallet;
        trigger.oracle_authority = oracle_authority;
        trigger.set_at = now;
        trigger.released = false;
        trigger.released_at = 0;
        trigger.observed_value = 0;
        trigger.observation_date = 0;
        trigger.data_hash = [0u8; 32];

        emit!(TriggerSet {
            round: trigger.funding_round,
            trigger: trigger_address,
            trigger_index,
            metric_id,
            threshold,
            tranche_amount,
            mint,
            ngo_wallet,
            oracle_authority,
        });
        Ok(())
    }

    /// Signed by the trigger's oracle authority. Checks the observation against
    /// the trigger (see logic::check_trigger_release), then moves the tranche
    /// from the escrow to the NGO's token account and records the observation.
    pub fn release_on_trigger(
        ctx: Context<ReleaseOnTrigger>,
        observed_value: i64,
        observation_date: i64,
        data_hash: [u8; 32],
    ) -> Result<()> {
        let now = Clock::get()?.unix_timestamp;
        let trigger_address = ctx.accounts.trigger.key();
        let escrow_info = ctx.accounts.escrow.to_account_info();
        let destination_info = ctx.accounts.ngo_token_account.to_account_info();
        require_keys_eq!(
            *escrow_info.owner,
            TOKEN_PROGRAM_ID,
            ErrorCode::InvalidTokenAccount
        );
        require_keys_eq!(
            *destination_info.owner,
            TOKEN_PROGRAM_ID,
            ErrorCode::InvalidTokenAccount
        );
        require_keys_neq!(
            escrow_info.key(),
            destination_info.key(),
            ErrorCode::InvalidTokenAccount
        );
        let escrow = logic::read_token_account(&escrow_info.try_borrow_data()?)?;
        let destination = logic::read_token_account(&destination_info.try_borrow_data()?)?;

        let trigger = &mut ctx.accounts.trigger;
        logic::check_payout_accounts(
            &escrow,
            &destination,
            &trigger.mint,
            &trigger_address,
            &trigger.ngo_wallet,
        )?;
        let terms = logic::TriggerTerms {
            released: trigger.released,
            threshold: trigger.threshold,
            tranche_amount: trigger.tranche_amount,
            set_at: trigger.set_at,
        };
        logic::check_trigger_release(&terms, observed_value, observation_date, now, escrow.amount)?;

        trigger.released = true;
        trigger.released_at = now;
        trigger.observed_value = observed_value;
        trigger.observation_date = observation_date;
        trigger.data_hash = data_hash;
        let amount = trigger.tranche_amount;

        let round_key = trigger.funding_round;
        let index = [trigger.trigger_index];
        let bump = [trigger.bump];
        let seeds: &[&[u8]] = &[TRIGGER_SEED, round_key.as_ref(), &index, &bump];
        let ix = Instruction {
            program_id: TOKEN_PROGRAM_ID,
            accounts: vec![
                AccountMeta::new(escrow_info.key(), false),
                AccountMeta::new(destination_info.key(), false),
                AccountMeta::new_readonly(trigger_address, true),
            ],
            data: logic::spl_transfer_data(amount),
        };
        invoke_signed(
            &ix,
            &[
                escrow_info,
                destination_info,
                trigger.to_account_info(),
                ctx.accounts.token_program.to_account_info(),
            ],
            &[seeds],
        )?;

        emit!(TriggerReleased {
            round: round_key,
            trigger: trigger_address,
            trigger_index: trigger.trigger_index,
            metric_id: trigger.metric_id,
            observed_value,
            threshold: trigger.threshold,
            observation_date,
            data_hash,
            amount,
            ngo_wallet: trigger.ngo_wallet,
            ngo_token_account: ctx.accounts.ngo_token_account.key(),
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

#[derive(Accounts)]
#[instruction(trigger_index: u8)]
pub struct SetTrigger<'info> {
    #[account(has_one = authority)]
    pub funding_round: Account<'info, FundingRound>,
    #[account(
        init,
        payer = authority,
        space = 8 + RoundTrigger::INIT_SPACE,
        seeds = [TRIGGER_SEED, funding_round.key().as_ref(), &[trigger_index]],
        bump
    )]
    pub trigger: Account<'info, RoundTrigger>,
    #[account(mut)]
    pub authority: Signer<'info>,
    pub system_program: Program<'info, System>,
}

#[derive(Accounts)]
pub struct ReleaseOnTrigger<'info> {
    pub funding_round: Account<'info, FundingRound>,
    #[account(
        mut,
        has_one = funding_round,
        has_one = oracle_authority,
        seeds = [TRIGGER_SEED, funding_round.key().as_ref(), &[trigger.trigger_index]],
        bump = trigger.bump
    )]
    pub trigger: Account<'info, RoundTrigger>,
    pub oracle_authority: Signer<'info>,
    /// SPL Token account owned by the trigger PDA, in the trigger's mint.
    /// CHECK: owner, mint and state are checked in the handler.
    #[account(mut)]
    pub escrow: UncheckedAccount<'info>,
    /// SPL Token account owned by the trigger's ngo_wallet, in the trigger's mint.
    /// CHECK: owner, mint and state are checked in the handler.
    #[account(mut)]
    pub ngo_token_account: UncheckedAccount<'info>,
    /// CHECK: the address constraint pins the classic SPL Token program.
    #[account(address = TOKEN_PROGRAM_ID @ ErrorCode::InvalidTokenProgram)]
    pub token_program: UncheckedAccount<'info>,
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

/// A parametric trigger on a funding round (PDA: ["trigger", round, [index]]).
/// The PDA also owns the escrow token account that holds the tranche.
#[account]
#[derive(InitSpace)]
pub struct RoundTrigger {
    pub bump: u8,
    pub funding_round: Pubkey,
    pub trigger_index: u8,
    /// 0 = degree heating weeks, 1 = THRESHOLD score, 2 = SST anomaly, 3 = bleaching alert level.
    pub metric_id: u8,
    /// Fixed point, two decimals (8.00 -> 800).
    pub threshold: i64,
    /// Base units of `mint` paid on release.
    pub tranche_amount: u64,
    pub mint: Pubkey,
    pub ngo_wallet: Pubkey,
    pub oracle_authority: Pubkey,
    pub set_at: i64,
    pub released: bool,
    pub released_at: i64,
    /// The observation that released the tranche (zero until then).
    pub observed_value: i64,
    pub observation_date: i64,
    pub data_hash: [u8; 32],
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

#[event]
pub struct TriggerSet {
    pub round: Pubkey,
    pub trigger: Pubkey,
    pub trigger_index: u8,
    pub metric_id: u8,
    pub threshold: i64,
    pub tranche_amount: u64,
    pub mint: Pubkey,
    pub ngo_wallet: Pubkey,
    pub oracle_authority: Pubkey,
}

#[event]
pub struct TriggerReleased {
    pub round: Pubkey,
    pub trigger: Pubkey,
    pub trigger_index: u8,
    pub metric_id: u8,
    pub observed_value: i64,
    pub threshold: i64,
    pub observation_date: i64,
    pub data_hash: [u8; 32],
    pub amount: u64,
    pub ngo_wallet: Pubkey,
    pub ngo_token_account: Pubkey,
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
    #[msg("The trigger index is out of range.")]
    InvalidTriggerIndex,
    #[msg("Unknown trigger metric id.")]
    InvalidMetric,
    #[msg("The trigger tranche amount must be greater than zero.")]
    InvalidTriggerAmount,
    #[msg("The default public key is not a valid mint.")]
    InvalidMint,
    #[msg("The NGO payout wallet is not valid.")]
    InvalidNgoWallet,
    #[msg("The default public key is not a valid oracle authority.")]
    InvalidOracleAuthority,
    #[msg("This trigger's tranche was already released.")]
    TriggerAlreadyReleased,
    #[msg("The observation date is in the future.")]
    ObservationInFuture,
    #[msg("The observation is from before the trigger was set.")]
    ObservationBeforeTrigger,
    #[msg("The observed value is below the trigger threshold.")]
    BelowThreshold,
    #[msg("The escrow does not hold the tranche amount.")]
    InsufficientEscrow,
    #[msg("Expected an initialized SPL Token account.")]
    InvalidTokenAccount,
    #[msg("The escrow token account is not in the trigger's mint.")]
    EscrowMintMismatch,
    #[msg("The escrow token account is not owned by the trigger.")]
    EscrowOwnerMismatch,
    #[msg("The NGO token account is not in the trigger's mint.")]
    DestinationMintMismatch,
    #[msg("The NGO token account does not belong to the trigger's NGO wallet.")]
    DestinationOwnerMismatch,
    #[msg("The token program must be the SPL Token program.")]
    InvalidTokenProgram,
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
        // bump + round + index + metric + threshold + tranche + mint + ngo + oracle
        // + set_at + released + released_at + value + date + hash
        assert_eq!(RoundTrigger::INIT_SPACE, 212);
    }

    #[test]
    fn error_codes_keep_v0_1_numbering() {
        let code = |e: ErrorCode| u32::from(e);
        assert_eq!(code(ErrorCode::InvalidTranche), 6000);
        assert_eq!(code(ErrorCode::TooManyCharities), 6009);
        assert_eq!(code(ErrorCode::NoTrancheReleased), 6025);
        // Trigger errors are appended after the v0.2 codes.
        assert_eq!(code(ErrorCode::InvalidTriggerIndex), 6026);
        assert_eq!(code(ErrorCode::BelowThreshold), 6035);
        assert_eq!(code(ErrorCode::InvalidTokenProgram), 6042);
    }

    #[test]
    fn token_program_id_is_spl_token() {
        assert_eq!(
            TOKEN_PROGRAM_ID.to_string(),
            "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
        );
    }
}
