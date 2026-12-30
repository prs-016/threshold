// node --test tests/   (no network, no keys)
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("path");

process.env.THRESHOLD_CHAIN_MODE = "mock";
delete process.env.SOLANA_PROGRAM_ID;
delete process.env.SOLANA_KEYPAIR_PATH;
delete process.env.SOLANA_KEYPAIR;

// Requiring the module must not run the CLI.
const logged = [];
const origLog = console.log;
console.log = (...args) => logged.push(args);
const client = require(path.resolve(__dirname, "../client/interact.js"));
const deploy = require(path.resolve(__dirname, "../client/deploy.js"));
console.log = origLog;

const { Keypair, PublicKey } = require("@solana/web3.js");
const { ThresholdFundClient, runCommand, loadIdl, deriveRoundPda, deriveContributionPda, toDonorHashBytes } = client;

test("require does not run the CLI", () => {
  assert.equal(logged.length, 0);
  assert.equal(typeof ThresholdFundClient, "function");
  assert.equal(typeof client.main, "function");
});

test("mock mode is the default and health is ok", async () => {
  const c = new ThresholdFundClient();
  assert.equal(c.mode, "mock");
  assert.equal(c.isConfiguredForDevnet(), false);
  const h = await c.health();
  assert.equal(h.ok, true);
  assert.equal(h.mode, "mock");
});

test("mock outputs keep their shape", async () => {
  const c = new ThresholdFundClient();
  const init = await c.initializeRound("great_barrier_reef", 1000, 2_000_000_000, []);
  assert.equal(init.status, "mock");
  assert.match(init.txHash, /^init_\d+_[0-9a-f]{8}$/);
  assert.match(init.roundPda, /^round_/);
  assert.deepEqual(init.tranchePercentages, [40, 30, 30]);
  assert.equal(init.warning, undefined);

  const contrib = await c.recordContribution("demo-round", 50, "abc");
  assert.equal(contrib.status, "mock");
  assert.match(contrib.txHash, /^contrib_/);
  assert.equal(contrib.amount, 50);

  const dis = await c.disburse("demo-round", 1, "wallet", 10, "hash");
  assert.equal(dis.status, "mock");
  assert.match(dis.txHash, /^disburse_/);
  assert.equal(dis.trancheIndex, 1);

  assert.equal((await c.submitProgressReport("r", "h")).status, "mock");
  assert.equal((await c.recordImpact("r", 40, 70)).status, "mock");

  const hist = await c.getTransactionHistory("demo-round");
  assert.equal(hist.length, 1);
  assert.equal(hist[0].mode, "mock");
});

test("runCommand dispatches and rejects unknown commands", async () => {
  const out = await runCommand(["record-contribution", "demo-round", "25"]);
  assert.equal(out.status, "mock");
  assert.equal(out.amount, 25);
  await assert.rejects(runCommand(["nope"]), /Unknown command: nope/);
  assert.match(await runCommand(["help"]), /Usage/);
});

test("devnet without config reports the problem and falls back to mock", async () => {
  const c = new ThresholdFundClient({ mode: "devnet", programId: "" });
  assert.equal(c.isConfiguredForDevnet(), false);
  const h = await c.health();
  assert.equal(h.ok, false);
  assert.match(h.message, /SOLANA_KEYPAIR_PATH/);

  const kp = Keypair.generate();
  process.env.SOLANA_KEYPAIR = JSON.stringify(Array.from(kp.secretKey));
  try {
    const inline = client.loadKeypair("");
    assert.ok(inline.wallet.publicKey.equals(kp.publicKey));
  } finally {
    delete process.env.SOLANA_KEYPAIR;
  }
  process.env.SOLANA_KEYPAIR = "[1,2,3]";
  try {
    assert.match(client.loadKeypair("").error, /Could not read keypair/);
  } finally {
    delete process.env.SOLANA_KEYPAIR;
  }
  const init = await c.initializeRound("reef", 1, 2, []);
  assert.equal(init.status, "mock");
  assert.match(init.warning, /Fell back to mock/);

  const bad = new ThresholdFundClient({ mode: "devnet", programId: "not-a-key", wallet: Keypair.generate() });
  assert.equal(bad.isConfiguredForDevnet(), false);
  assert.match((await bad.health()).message, /not a valid public key/);
});

test("deploy.validateEnv handles mock and missing devnet config without network", async () => {
  assert.equal((await deploy.validateEnv({ mode: "mock", rpcUrl: "x", programId: "", keypairPath: "" })).ok, true);
  const missing = await deploy.validateEnv({ mode: "devnet", rpcUrl: "x", programId: "", keypairPath: "" });
  assert.equal(missing.ok, false);
  const badKey = await deploy.validateEnv({ mode: "devnet", rpcUrl: "x", programId: "zzz", keypairPath: "k.json" });
  assert.match(badKey.message, /not a valid public key/);
  const noFile = await deploy.validateEnv({
    mode: "devnet", rpcUrl: "x", programId: Keypair.generate().publicKey.toBase58(), keypairPath: "does/not/exist.json",
  });
  assert.match(noFile.message, /Keypair file not found/);
});

test("donor hash: hex passes through, other strings are hashed", () => {
  const hex = "ab".repeat(32);
  assert.deepEqual(toDonorHashBytes(hex), Array.from(Buffer.from(hex, "hex")));
  assert.equal(toDonorHashBytes("demo@example.com").length, 32);
});

test("IDL matches the program's instructions and accounts", () => {
  const idl = loadIdl();
  assert.equal(idl.metadata.name, "threshold_fund");
  assert.deepEqual(
    idl.instructions.map((i) => i.name).sort(),
    [
      "disburse_tranche", "initialize_round", "record_contribution", "record_impact",
      "release_on_trigger", "set_trigger", "submit_progress_report",
    ]
  );
  assert.deepEqual(idl.accounts.map((a) => a.name).sort(), ["Contribution", "FundingRound", "RoundTrigger"]);
  const init = idl.instructions.find((i) => i.name === "initialize_round");
  assert.deepEqual(init.args.map((a) => a.name), [
    "round_id", "region_id", "target_amount", "deadline", "charity_wallets", "tranche_percentages",
  ]);
});

test("devnet instruction builders work offline with Anchor", async () => {
  const idl = loadIdl();
  const wallet = Keypair.generate();
  const programId = Keypair.generate().publicKey;
  const c = new ThresholdFundClient({ mode: "devnet", programId: programId.toBase58(), wallet, rpcUrl: "http://127.0.0.1:1" });
  assert.equal(c.isConfiguredForDevnet(), true);
  const disc = (name) => Buffer.from(idl.instructions.find((i) => i.name === name).discriminator);

  const charity = Keypair.generate().publicKey.toBase58();
  const { ix, roundPda } = await c.buildInitializeRoundIx({
    roundId: 7n, regionId: "great_barrier_reef", targetAmount: 1000, deadline: 2_000_000_000,
    charityWallets: [charity], tranchePercentages: [40, 30, 30],
  });
  assert.ok(ix.programId.equals(programId));
  assert.ok(roundPda.equals(deriveRoundPda(programId, wallet.publicKey, 7n)));
  assert.deepEqual(ix.data.subarray(0, 8), disc("initialize_round"));
  assert.equal(ix.data.readBigUInt64LE(8), 7n);
  assert.deepEqual(ix.keys.map((k) => [k.pubkey.toBase58(), k.isSigner, k.isWritable]), [
    [roundPda.toBase58(), false, true],
    [wallet.publicKey.toBase58(), true, true],
    ["11111111111111111111111111111111", false, false],
  ]);
  assert.ok(c.resolveRoundPda("7").equals(roundPda));
  assert.ok(c.resolveRoundPda(roundPda.toBase58()).equals(roundPda));
  assert.throws(() => c.resolveRoundPda("demo-round"), /PDA address or a numeric round id/);

  const contrib = await c.buildRecordContributionIx({ roundPda, contributionId: 9n, amount: 50, donorHash: "x" });
  assert.ok(contrib.contributionPda.equals(deriveContributionPda(programId, roundPda, 9n)));
  assert.deepEqual(contrib.ix.data.subarray(0, 8), disc("record_contribution"));
  assert.equal(contrib.ix.data.length, 8 + 8 + 8 + 32);

  const dis = await c.buildAuthorityIx("disburseTranche", [1], roundPda);
  assert.deepEqual(dis.data, Buffer.concat([disc("disburse_tranche"), Buffer.from([1])]));
  assert.equal(dis.keys[1].isSigner, true);

  const impact = await c.buildAuthorityIx("recordImpact", [40, 70], roundPda);
  assert.deepEqual(impact.data, Buffer.concat([disc("record_impact"), Buffer.from([40, 70])]));
});

test("PublicKey sanity for the IDL address", () => {
  assert.doesNotThrow(() => new PublicKey(loadIdl().address));
});

test("devnet mode refuses an RPC URL that is not devnet or a local validator", () => {
  const { isDevnetOrLocalUrl } = client;
  assert.equal(isDevnetOrLocalUrl("https://api.devnet.solana.com"), true);
  assert.equal(isDevnetOrLocalUrl("http://127.0.0.1:8899"), true);
  assert.equal(isDevnetOrLocalUrl("https://api.mainnet-beta.solana.com"), false);
  assert.equal(isDevnetOrLocalUrl("https://mainnet.example.com/?cluster=devnet"), false);
  assert.equal(isDevnetOrLocalUrl("not a url"), false);
  const wallet = Keypair.generate();
  const programId = Keypair.generate().publicKey.toBase58();
  const mainnet = new ThresholdFundClient({ mode: "devnet", programId, wallet, rpcUrl: "https://api.mainnet-beta.solana.com" });
  assert.equal(mainnet.isConfiguredForDevnet(), false);
  assert.match(mainnet.missingConfigMessage(), /devnet/);
  const devnet = new ThresholdFundClient({ mode: "devnet", programId, wallet, rpcUrl: "https://api.devnet.solana.com" });
  assert.equal(devnet.isConfiguredForDevnet(), true);
});
