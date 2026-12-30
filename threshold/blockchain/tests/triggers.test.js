// Parametric triggers: IDL shape, offline instruction builders, PDAs and
// encodings. No network, no keys.
const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("crypto");
const path = require("path");

process.env.THRESHOLD_CHAIN_MODE = "mock";
delete process.env.SOLANA_PROGRAM_ID;
delete process.env.SOLANA_KEYPAIR_PATH;
delete process.env.SOLANA_KEYPAIR;

const { Keypair, PublicKey } = require("@solana/web3.js");
const client = require(path.resolve(__dirname, "../client/interact.js"));
const {
  ThresholdFundClient, loadIdl, runCommand, deriveRoundPda, deriveTriggerPda, deriveAssociatedTokenAccount,
  buildCreateAtaIdempotentIx, buildSplTransferIx, toFixedPoint, metricId, toDataHashBytes,
  TOKEN_PROGRAM_ID, ASSOCIATED_TOKEN_PROGRAM_ID, DEVNET_USDC_MINT,
} = client;

// Fixed keys shared with backend/tests/test_oracle.py (same seeds there).
const PROGRAM_ID = new PublicKey("Fg6PaFpoGXkYsidMpWxTWqkZUNkqYt6M8oR9P4K6qS11");
const AUTHORITY = Keypair.fromSeed(Uint8Array.from({ length: 32 }, (_, i) => i + 1));
const NGO = Keypair.fromSeed(new Uint8Array(32).fill(7)).publicKey;
const ORACLE = Keypair.fromSeed(new Uint8Array(32).fill(9));
const HASH = crypto.createHash("sha256").update("readings").digest("hex");

function devnetClient(wallet) {
  return new ThresholdFundClient({ mode: "devnet", programId: PROGRAM_ID.toBase58(), wallet, rpcUrl: "http://127.0.0.1:1" });
}

const disc = (name) => Buffer.from(loadIdl().instructions.find((i) => i.name === name).discriminator);
const metas = (ix) => ix.keys.map((k) => [k.pubkey.toBase58(), k.isSigner, k.isWritable]);

test("IDL: trigger instructions, account, events and appended error codes", () => {
  const idl = loadIdl();
  const setTrigger = idl.instructions.find((i) => i.name === "set_trigger");
  assert.deepEqual(setTrigger.args.map((a) => a.name), [
    "trigger_index", "metric_id", "threshold", "tranche_amount", "mint", "ngo_wallet", "oracle_authority",
  ]);
  assert.deepEqual(setTrigger.accounts.map((a) => a.name), ["funding_round", "trigger", "authority", "system_program"]);
  const release = idl.instructions.find((i) => i.name === "release_on_trigger");
  assert.deepEqual(release.args.map((a) => a.name), ["observed_value", "observation_date", "data_hash"]);
  assert.deepEqual(release.accounts.map((a) => a.name), [
    "funding_round", "trigger", "oracle_authority", "escrow", "ngo_token_account", "token_program",
  ]);
  assert.equal(release.accounts.find((a) => a.name === "oracle_authority").signer, true);
  assert.equal(release.accounts.find((a) => a.name === "token_program").address, TOKEN_PROGRAM_ID.toBase58());
  assert.deepEqual(idl.events.map((e) => e.name).filter((n) => n.startsWith("Trigger")), ["TriggerReleased", "TriggerSet"]);
  const released = idl.types.find((t) => t.name === "TriggerReleased");
  assert.deepEqual(released.type.fields.map((f) => f.name), [
    "round", "trigger", "trigger_index", "metric_id", "observed_value", "threshold", "observation_date",
    "data_hash", "amount", "ngo_wallet", "ngo_token_account",
  ]);
  // Old codes keep their numbers; trigger codes follow.
  const code = (name) => idl.errors.find((e) => e.name === name).code;
  assert.equal(code("NoTrancheReleased"), 6025);
  assert.equal(code("InvalidTriggerIndex"), 6026);
  assert.equal(code("BelowThreshold"), 6035);
  assert.equal(code("InvalidTokenProgram"), 6042);
});

test("discriminators are Anchor's sha256 prefixes", () => {
  const sha = (s) => crypto.createHash("sha256").update(s).digest().subarray(0, 8);
  assert.deepEqual(disc("set_trigger"), sha("global:set_trigger"));
  assert.deepEqual(disc("release_on_trigger"), sha("global:release_on_trigger"));
  const acct = loadIdl().accounts.find((a) => a.name === "RoundTrigger");
  assert.deepEqual(Buffer.from(acct.discriminator), sha("account:RoundTrigger"));
});

test("fixed point, metric ids and data hashes", () => {
  assert.equal(toFixedPoint(8), 800n);
  assert.equal(toFixedPoint(8.25), 825n);
  assert.equal(toFixedPoint(0.285), 29n);
  assert.equal(toFixedPoint(-1.5), -150n);
  assert.throws(() => toFixedPoint("x"), /Not a number/);
  assert.equal(metricId("dhw"), 0);
  assert.equal(metricId("score"), 1);
  assert.equal(metricId("3"), 3);
  assert.throws(() => metricId("rain"), /Unknown metric/);
  assert.equal(toDataHashBytes(HASH).length, 32);
  assert.throws(() => toDataHashBytes("abc"), /64 hex/);
});

test("trigger PDA and escrow ATA are derived from fixed seeds", () => {
  const roundPda = deriveRoundPda(PROGRAM_ID, AUTHORITY.publicKey, 1234567890123n);
  const t0 = deriveTriggerPda(PROGRAM_ID, roundPda, 0);
  const t1 = deriveTriggerPda(PROGRAM_ID, roundPda, 1);
  assert.notEqual(t0.toBase58(), t1.toBase58());
  const [expected] = PublicKey.findProgramAddressSync([Buffer.from("trigger"), roundPda.toBuffer(), Buffer.from([0])], PROGRAM_ID);
  assert.ok(t0.equals(expected));
  // The escrow is the trigger PDA's associated token account (owner off curve).
  const escrow = deriveAssociatedTokenAccount(t0, DEVNET_USDC_MINT);
  const [ata] = PublicKey.findProgramAddressSync(
    [t0.toBuffer(), TOKEN_PROGRAM_ID.toBuffer(), new PublicKey(DEVNET_USDC_MINT).toBuffer()],
    ASSOCIATED_TOKEN_PROGRAM_ID
  );
  assert.ok(escrow.equals(ata));
  // Printed for the cross-language check in backend/tests/test_oracle.py.
  assert.equal(roundPda.toBase58(), "DC1BrT4hqrE8ySArAqfezgocEojJ36vSzadAV7RNuoKU");
});

test("set_trigger builder encodes args and accounts offline", async () => {
  const c = devnetClient(AUTHORITY);
  const roundPda = deriveRoundPda(PROGRAM_ID, AUTHORITY.publicKey, 1234567890123n);
  const { ix, triggerPda, escrow } = await c.buildSetTriggerIx({
    roundPda, triggerIndex: 0, metric: "dhw", threshold: toFixedPoint(8), trancheAmount: 5_000_000_000n,
    mint: DEVNET_USDC_MINT, ngoWallet: NGO, oracleAuthority: ORACLE.publicKey,
  });
  assert.ok(ix.programId.equals(PROGRAM_ID));
  assert.deepEqual(ix.data.subarray(0, 8), disc("set_trigger"));
  assert.equal(ix.data.length, 8 + 1 + 1 + 8 + 8 + 32 * 3);
  assert.equal(ix.data[8], 0); // trigger_index
  assert.equal(ix.data[9], 0); // metric_id (dhw)
  assert.equal(ix.data.readBigInt64LE(10), 800n);
  assert.equal(ix.data.readBigUInt64LE(18), 5_000_000_000n);
  assert.ok(new PublicKey(ix.data.subarray(26, 58)).equals(new PublicKey(DEVNET_USDC_MINT)));
  assert.ok(new PublicKey(ix.data.subarray(58, 90)).equals(NGO));
  assert.ok(new PublicKey(ix.data.subarray(90, 122)).equals(ORACLE.publicKey));
  assert.deepEqual(metas(ix), [
    [roundPda.toBase58(), false, false],
    [triggerPda.toBase58(), false, true],
    [AUTHORITY.publicKey.toBase58(), true, true],
    ["11111111111111111111111111111111", false, false],
  ]);
  assert.ok(escrow.equals(deriveAssociatedTokenAccount(triggerPda, DEVNET_USDC_MINT)));
  // Fixed bytes shared with the Python builder test.
  assert.equal(
    ix.data.toString("hex"),
    "88a37b23f1818f5f0000200300000000000000f2052a01000000" +
      new PublicKey(DEVNET_USDC_MINT).toBuffer().toString("hex") + NGO.toBuffer().toString("hex") +
      ORACLE.publicKey.toBuffer().toString("hex")
  );
});

test("release_on_trigger builder: oracle signs, escrow and NGO account are ATAs", async () => {
  const c = devnetClient(ORACLE);
  const roundPda = deriveRoundPda(PROGRAM_ID, AUTHORITY.publicKey, 1234567890123n);
  const { ix, triggerPda, escrow, ngoTokenAccount } = await c.buildReleaseOnTriggerIx({
    roundPda, triggerIndex: 0, observedValue: 812n, observationDate: 1_798_675_200, dataHash: HASH,
    mint: DEVNET_USDC_MINT, ngoWallet: NGO,
  });
  assert.deepEqual(ix.data.subarray(0, 8), disc("release_on_trigger"));
  assert.equal(ix.data.length, 8 + 8 + 8 + 32);
  assert.equal(ix.data.readBigInt64LE(8), 812n);
  assert.equal(ix.data.readBigInt64LE(16), 1_798_675_200n);
  assert.equal(ix.data.subarray(24).toString("hex"), HASH);
  assert.deepEqual(metas(ix), [
    [roundPda.toBase58(), false, false],
    [triggerPda.toBase58(), false, true],
    [ORACLE.publicKey.toBase58(), true, false],
    [escrow.toBase58(), false, true],
    [ngoTokenAccount.toBase58(), false, true],
    [TOKEN_PROGRAM_ID.toBase58(), false, false],
  ]);
  assert.ok(ngoTokenAccount.equals(deriveAssociatedTokenAccount(NGO, DEVNET_USDC_MINT)));
});

test("token instructions: ATA create-idempotent and SPL transfer", () => {
  const payer = ORACLE.publicKey;
  const create = buildCreateAtaIdempotentIx(payer, NGO, DEVNET_USDC_MINT);
  assert.ok(create.programId.equals(ASSOCIATED_TOKEN_PROGRAM_ID));
  assert.deepEqual(create.data, Buffer.from([1]));
  assert.deepEqual(metas(create)[0], [payer.toBase58(), true, true]);
  assert.equal(metas(create)[1][0], deriveAssociatedTokenAccount(NGO, DEVNET_USDC_MINT).toBase58());
  const transfer = buildSplTransferIx(payer, NGO, payer, 5_000_000_000n);
  assert.ok(transfer.programId.equals(TOKEN_PROGRAM_ID));
  assert.equal(transfer.data.toString("hex"), "0300f2052a01000000");
  assert.equal(transfer.keys[2].isSigner, true);
});

test("mock mode: trigger commands never touch the network", async () => {
  const c = new ThresholdFundClient();
  const set = await c.setTrigger("demo-round", { threshold: 8, trancheAmount: 1, ngoWallet: NGO.toBase58() });
  assert.equal(set.status, "mock");
  assert.match(set.txHash, /^trigger_/);
  assert.equal(set.threshold, "800");
  assert.equal((await c.fundEscrow("demo-round", 0, 10)).status, "mock");
  assert.equal((await c.getTrigger("demo-round", 0)).released, false);
  const rel = await c.releaseOnTrigger("demo-round", 0, { observedValue: 9, observationDate: 1, dataHash: HASH });
  assert.equal(rel.status, "mock");
  assert.match(rel.txHash, /^release_/);
  const viaCli = await runCommand(["set-trigger", "demo-round", "0", "dhw", "8", "100"]);
  assert.equal(viaCli.status, "mock");
  assert.match(await runCommand(["help"]), /release-trigger/);
});
