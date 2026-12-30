# THRESHOLD on Solana

This folder holds the THRESHOLD funding program (an Anchor program) and a small
Node client that the rest of the app can call.

## What the program does

`threshold_fund` keeps a public, tamper-evident record of each reef funding round.

| Instruction | Who | What it checks |
|---|---|---|
| `initialize_round(round_id, region_id, target_amount, deadline, charity_wallets, tranche_percentages)` | round authority | region id is 1-32 chars of `[A-Za-z0-9_-]`; target > 0; deadline in the future and at most 366 days away; 1-8 distinct, non-default charity wallets; three positive tranche percentages that add up to 100 |
| `record_contribution(contribution_id, amount, donor_hash)` | round authority | amount > 0; round is `Open`; the cluster clock is before the deadline. The contribution that reaches the target moves the round to `Funded` |
| `disburse_tranche(tranche_index)` | round authority | tranches go out strictly in order 0, 1, 2; tranche 0 needs `Funded`; tranches 1 and 2 need `Deploying` and a progress report filed after the previous tranche. The last tranche closes the round |
| `submit_progress_report(hash)` | round authority | only while `Deploying`; one report per released tranche; hash is 1-64 ASCII letters/digits (a hex SHA-256 or an IPFS CID) |
| `record_impact(pre_score, post_score)` | round authority | scores 0-100; at least one tranche released |
| `set_trigger(trigger_index, metric_id, threshold, tranche_amount, mint, ngo_wallet, oracle_authority)` | round authority | index 0-3; metric id 0-3; tranche > 0; non-default mint, NGO wallet and oracle; the NGO wallet is not the trigger itself. Cannot be changed afterwards |
| `release_on_trigger(observed_value, observation_date, data_hash)` | the trigger's oracle authority | not released before; observation not in the future and not before the day the trigger was set; value >= threshold; escrow (owned by the trigger PDA, trigger's mint) holds the tranche; destination is the NGO wallet's token account in the same mint. Then transfers the tranche (SPL Token CPI) |

Status flow: `Open -> Funded -> Deploying -> Closed`.

Accounts are PDAs:

- round: `["round", authority, round_id (u64 LE)]`
- contribution: `["contribution", round, contribution_id (u64 LE)]`
- trigger: `["trigger", round, [trigger_index]]` (also the owner of its escrow token account)

Each instruction emits an event (`RoundInitialized`, `ContributionRecorded`,
`ProgressReportSubmitted`, `TrancheDisbursed` with the tranche amount,
`ImpactRecorded`, `TriggerSet`, `TriggerReleased` with the observed value,
date and data hash) so an indexer can rebuild history from transaction logs.

The milestone flow records money movements; it does not hold funds.
Contributions are collected off chain (card payments) and the authority mirrors
them on chain. Parametric triggers are the exception: their tranche sits in an
SPL Token escrow (devnet USDC) owned by the trigger PDA until the oracle
releases it (see `../docs/triggers.rst`).
Donors are stored only as a 32-byte hash.

All rules live in `programs/threshold_fund/src/logic.rs` as plain Rust
functions, so they are unit tested without a validator. Custom error codes
start at 6000; the first ten keep their original numbers.

## Layout

```
programs/threshold_fund/   Anchor program (lib.rs = accounts + handlers, logic.rs = rules + tests)
idl/threshold_fund.json    IDL generated from the program (used by the Node client)
client/interact.js         ThresholdFundClient + CLI (mock or devnet)
client/deploy.js           Environment / deployment checks
tests/client.test.js       Offline Node tests (mock outputs, IDL, instruction encoding)
tests/triggers.test.js     Offline Node tests for the trigger builders, PDAs and token instructions
tests/localnet.integration.test.js   Full lifecycle against a local validator (runs under `anchor test`)
```

## Running without Solana (default)

```bash
npm install
npm test                       # node --test, no network
node client/interact.js health # {"ok": true, "mode": "mock", ...}
cargo test                     # Rust unit tests for the program rules
```

Mock mode returns fake transaction ids such as `contrib_1735600000000_ab12cd34`
and makes no network calls.

## Building and deploying to devnet

Requirements: Rust (the version in `rust-toolchain.toml` is picked up
automatically), the Solana CLI (Agave 2.x), and Anchor CLI **0.31.1**
(`avm install 0.31.1 && avm use 0.31.1`). See the official Anchor install guide.

```bash
cd threshold/blockchain

# 1. Signer for deploys and for the app (never commit it; keypairs/ is gitignored)
mkdir -p keypairs
solana-keygen new --no-bip39-passphrase -o keypairs/threshold-devnet.json
solana config set --url devnet --keypair keypairs/threshold-devnet.json
solana airdrop 2        # or use https://faucet.solana.com

# 2. Build once, then sync the program id. REQUIRED before the first deploy:
#    the id in declare_id!/Anchor.toml is a placeholder and must match
#    target/deploy/threshold_fund-keypair.json.
anchor build
anchor keys sync
anchor build            # rebuild with the synced id

# 3. Local end-to-end test (starts a validator, deploys, runs tests/*.test.js)
anchor test

# 4. Deploy to devnet
anchor deploy --provider.cluster devnet
npm run idl:copy        # refresh idl/threshold_fund.json (now carries the real address)
```

Then point the app at it (in `threshold/.env`):

```bash
THRESHOLD_CHAIN_MODE=devnet
SOLANA_PROGRAM_ID=<program id printed by anchor keys sync>
SOLANA_KEYPAIR_PATH=./blockchain/keypairs/threshold-devnet.json
SOLANA_RPC_URL=https://api.devnet.solana.com
```

and check it:

```bash
node client/deploy.js validate-env   # program deployed? wallet funded?
node client/interact.js health
node client/interact.js init-round great_barrier_reef 1000000 "" <CHARITY_WALLET>
node client/interact.js record-contribution <ROUND_PDA> 50 donor@example.com
node client/interact.js get-round <ROUND_PDA>
```

The deploy keypair's public key becomes the round authority. Keep its
upgrade authority on a separate keypair (or a multisig) before mainnet.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `THRESHOLD_CHAIN_MODE` | `mock` | `mock` or `devnet` |
| `SOLANA_RPC_URL` | devnet public RPC | RPC endpoint |
| `SOLANA_PROGRAM_ID` | empty | deployed `threshold_fund` program id |
| `SOLANA_KEYPAIR_PATH` | empty | path to the signer keypair JSON (relative to `threshold/`, or `~/...`) |
| `SOLANA_KEYPAIR` | empty | the same keypair as an inline JSON array (used if `SOLANA_KEYPAIR_PATH` is empty; this is what the backend reads) |

If devnet mode is selected but something is missing, `health` reports what is
missing and the write commands fall back to mock results with a `warning` field.

## Regenerating the IDL

`anchor build` writes `target/idl/threshold_fund.json`; copy it over
`idl/threshold_fund.json` (`npm run idl:copy`) whenever the program's
instructions, accounts, events or errors change. The committed IDL was
generated from this source with Anchor's IDL builder (anchor-lang-idl 0.1.x).

## Versions

- anchor-lang `=0.31.1`, `@coral-xyz/anchor` `0.31.1`
- `Cargo.lock` is committed; Anchor's sub-crates are locked to 0.31.1 and
  `solana-account-info` to 2.2.1 (2.3 deprecates `realloc`, which Anchor's
  generated code still calls).
