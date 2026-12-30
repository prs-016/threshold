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
