// End-to-end run of the program on a local validator.
// Runs under `anchor test` (which sets ANCHOR_PROVIDER_URL and ANCHOR_WALLET
// and deploys the freshly built program). Skipped otherwise.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs");
const path = require("path");
const { Keypair } = require("@solana/web3.js");
const { ThresholdFundClient } = require("../client/interact");

const RPC = process.env.ANCHOR_PROVIDER_URL;
const skip = RPC ? false : "set by `anchor test` (ANCHOR_PROVIDER_URL not set)";

function programId() {
  const built = path.resolve(__dirname, "../target/idl/threshold_fund.json");
  const idlPath = fs.existsSync(built) ? built : path.resolve(__dirname, "../idl/threshold_fund.json");
  return JSON.parse(fs.readFileSync(idlPath, "utf8")).address;
}

async function expectProgramError(promise, name) {
  await assert.rejects(promise, (err) => {
    const text = `${err.message}\n${(err.logs || err.transactionLogs || []).join("\n")}`;
    assert.match(text, new RegExp(name));
    return true;
  });
}

test("full funding round lifecycle on localnet", { skip }, async () => {
  const secret = JSON.parse(fs.readFileSync(process.env.ANCHOR_WALLET, "utf8"));
  const wallet = Keypair.fromSecretKey(Uint8Array.from(secret));
  const c = new ThresholdFundClient({ mode: "devnet", rpcUrl: RPC, programId: programId(), wallet });
  assert.equal(c.isConfiguredForDevnet(), true);

  const charity = Keypair.generate().publicKey.toBase58();
  const now = Math.floor(Date.now() / 1000);

  await expectProgramError(c.initializeRound("reef", 1000, now - 10, [charity]), "DeadlineInPast");
  await expectProgramError(
    c.initializeRound("reef", 1000, now + 3600, [charity], { tranchePercentages: [50, 30, 30] }),
    "InvalidTrancheConfiguration"
  );

  const round = await c.initializeRound("great_barrier_reef", 1000, now + 3600, [charity]);
  assert.equal(round.status, "confirmed");

  await c.recordContribution(round.roundPda, 600, "a@example.com");
  await expectProgramError(c.disburse(round.roundPda, 0), "RoundNotFunded");
  await c.recordContribution(round.roundPda, 500, "b@example.com");
  let state = await c.getRound(round.roundPda);
  assert.equal(state.roundStatus, "funded");
  assert.equal(state.raisedAmount, "1100");

  await expectProgramError(c.recordContribution(round.roundPda, 1, "c@example.com"), "RoundNotOpen");
  await expectProgramError(c.disburse(round.roundPda, 1), "TrancheOutOfOrder");

  await c.disburse(round.roundPda, 0);
  await expectProgramError(c.disburse(round.roundPda, 1), "MissingProgressReport");
  await c.disburse(round.roundPda, 1, null, null, "a".repeat(64));
  await expectProgramError(c.disburse(round.roundPda, 2), "MissingProgressReport");
  await c.submitProgressReport(round.roundPda, "b".repeat(64));
  await c.disburse(round.roundPda, 2);
  await expectProgramError(c.recordImpact(round.roundPda, 40, 101), "InvalidImpactScore");
  await c.recordImpact(round.roundPda, 40, 72);

  state = await c.getRound(round.roundPda);
  assert.equal(state.roundStatus, "closed");
  assert.deepEqual(state.trancheReleased, [true, true, true]);
  assert.equal(state.progressReports, 2);
  assert.equal(state.postScore, 72);
});

// Parametric trigger on localnet: a throwaway 6-decimal mint stands in for
// devnet USDC. Needs `anchor test` like the test above.
test("trigger releases the escrowed tranche once, at or above the threshold", { skip }, async () => {
  const crypto = require("crypto");
  const { SystemProgram, Transaction, TransactionInstruction } = require("@solana/web3.js");
  const {
    TOKEN_PROGRAM_ID, buildCreateAtaIdempotentIx, deriveAssociatedTokenAccount, toFixedPoint,
  } = require("../client/interact");

  const secret = JSON.parse(fs.readFileSync(process.env.ANCHOR_WALLET, "utf8"));
  const wallet = Keypair.fromSecretKey(Uint8Array.from(secret));
  const c = new ThresholdFundClient({ mode: "devnet", rpcUrl: RPC, programId: programId(), wallet });
  const conn = c.connection;
  const send = (ixs, signers = []) => c.program().provider.sendAndConfirm(new Transaction().add(...ixs), signers);

  // Mint (InitializeMint2 = 20) and 10 tokens to the wallet (MintTo = 7).
  const mint = Keypair.generate();
  const rent = await conn.getMinimumBalanceForRentExemption(82);
  const u64 = (n) => { const b = Buffer.alloc(8); b.writeBigUInt64LE(BigInt(n)); return b; };
  await send([
    SystemProgram.createAccount({ fromPubkey: wallet.publicKey, newAccountPubkey: mint.publicKey, lamports: rent, space: 82, programId: TOKEN_PROGRAM_ID }),
    new TransactionInstruction({
      programId: TOKEN_PROGRAM_ID,
      keys: [{ pubkey: mint.publicKey, isSigner: false, isWritable: true }],
      data: Buffer.concat([Buffer.from([20, 6]), wallet.publicKey.toBuffer(), Buffer.from([0])]),
    }),
    buildCreateAtaIdempotentIx(wallet.publicKey, wallet.publicKey, mint.publicKey),
  ], [mint]);
  const walletAta = deriveAssociatedTokenAccount(wallet.publicKey, mint.publicKey);
  await send([new TransactionInstruction({
    programId: TOKEN_PROGRAM_ID,
    keys: [
      { pubkey: mint.publicKey, isSigner: false, isWritable: true },
      { pubkey: walletAta, isSigner: false, isWritable: true },
      { pubkey: wallet.publicKey, isSigner: true, isWritable: false },
    ],
    data: Buffer.concat([Buffer.from([7]), u64(10_000_000)]),
  })]);

  const now = Math.floor(Date.now() / 1000);
  const round = await c.initializeRound("great_barrier_reef", 1000, now + 3600, [Keypair.generate().publicKey.toBase58()]);
  const ngo = Keypair.generate().publicKey.toBase58();
  const set = await c.setTrigger(round.roundPda, {
    triggerIndex: 0, metric: "dhw", threshold: 8, trancheAmount: 4_000_000n, mint: mint.publicKey.toBase58(), ngoWallet: ngo,
  });
  assert.equal(set.status, "confirmed");
  await expectProgramError(
    c.setTrigger(round.roundPda, { triggerIndex: 4, threshold: 8, trancheAmount: 1n, mint: mint.publicKey.toBase58(), ngoWallet: ngo }),
    "InvalidTriggerIndex"
  );

  const hash = crypto.createHash("sha256").update("readings").digest("hex");
  const obs = { observationDate: now - 60, dataHash: hash };
  await expectProgramError(c.releaseOnTrigger(round.roundPda, 0, { ...obs, observedValue: 9 }), "InvalidTokenAccount|AccountNotInitialized");
  await c.fundEscrow(round.roundPda, 0, 3_000_000n, mint.publicKey.toBase58());
  await expectProgramError(c.releaseOnTrigger(round.roundPda, 0, { ...obs, observedValue: 7.99 }), "BelowThreshold");
  await expectProgramError(c.releaseOnTrigger(round.roundPda, 0, { ...obs, observedValue: 9 }), "InsufficientEscrow");
  await c.fundEscrow(round.roundPda, 0, 1_000_000n, mint.publicKey.toBase58());
  const rel = await c.releaseOnTrigger(round.roundPda, 0, { ...obs, observedValue: 8 });
  assert.equal(rel.status, "confirmed");
  const paid = await conn.getTokenAccountBalance(deriveAssociatedTokenAccount(ngo, mint.publicKey));
  assert.equal(paid.value.amount, "4000000");
  await expectProgramError(c.releaseOnTrigger(round.roundPda, 0, { ...obs, observedValue: 9 }), "TriggerAlreadyReleased");

  const t = await c.getTrigger(round.roundPda, 0);
  assert.equal(t.released, true);
  assert.equal(t.observedValue, toFixedPoint(8).toString());
  assert.equal(t.dataHash, hash);
});
