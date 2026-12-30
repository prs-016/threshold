// THRESHOLD funding program client.
//
// Mock mode (the default, THRESHOLD_CHAIN_MODE unset or "mock") never touches
// the network and returns fake transaction ids, so the app runs with no keys.
// Devnet mode (THRESHOLD_CHAIN_MODE=devnet) sends real Anchor instructions to
// the program at SOLANA_PROGRAM_ID, signed by the keypair at SOLANA_KEYPAIR_PATH.
//
// Usage: node client/interact.js <command> [args]   (see `help`)

const path = require("path");
require("dotenv").config({ path: path.resolve(__dirname, "../../.env") });

const fs = require("fs");
const os = require("os");
const crypto = require("crypto");
const { Connection, Keypair, PublicKey, Transaction, clusterApiUrl } = require("@solana/web3.js");

const REPO_ROOT = path.resolve(__dirname, "../..");
const IDL_PATH = path.resolve(__dirname, "../idl/threshold_fund.json");
const ROUND_SEED = Buffer.from("round");
const CONTRIBUTION_SEED = Buffer.from("contribution");
const SYSTEM_PROGRAM_ID = new PublicKey("11111111111111111111111111111111");
const DEFAULT_TRANCHES = [40, 30, 30];

function getMode() {
  const mode = (process.env.THRESHOLD_CHAIN_MODE || "mock").trim().toLowerCase();
  return mode === "devnet" ? "devnet" : "mock";
}

function resolveRpcUrl() {
  return process.env.SOLANA_RPC_URL || clusterApiUrl("devnet");
}

function loadIdl() {
  return JSON.parse(fs.readFileSync(IDL_PATH, "utf8"));
}

function resolveKeypairPath(p) {
  if (p.startsWith("~")) return path.join(os.homedir(), p.slice(1));
  return path.resolve(REPO_ROOT, p);
}

function keypairFromJson(text) {
  try {
    return { wallet: Keypair.fromSecretKey(Uint8Array.from(JSON.parse(text))), error: null };
  } catch (err) {
    return { wallet: null, error: `Could not read keypair: ${err.message}` };
  }
}

// Signer from SOLANA_KEYPAIR_PATH (a keypair file) or, failing that,
// SOLANA_KEYPAIR (the same JSON array inline, as the backend uses it).
// Returns { wallet, error }. Never throws.
function loadKeypair(keypairPath = process.env.SOLANA_KEYPAIR_PATH || "") {
  if (!keypairPath) {
    const inline = (process.env.SOLANA_KEYPAIR || "").trim();
    if (inline) return keypairFromJson(inline);
    return { wallet: null, error: "SOLANA_KEYPAIR_PATH (or SOLANA_KEYPAIR) is not set." };
  }
  const resolved = resolveKeypairPath(keypairPath);
  if (!fs.existsSync(resolved)) {
    return { wallet: null, error: `Keypair file not found: ${resolved}` };
  }
  return keypairFromJson(fs.readFileSync(resolved, "utf8"));
}

function parsePublicKey(value) {
  try {
    return new PublicKey(value);
  } catch {
    return null;
  }
}

function u64Le(n) {
  const buf = Buffer.alloc(8);
  buf.writeBigUInt64LE(BigInt(n));
  return buf;
}

function deriveRoundPda(programId, authority, roundId) {
  return PublicKey.findProgramAddressSync(
    [ROUND_SEED, new PublicKey(authority).toBuffer(), u64Le(roundId)],
    new PublicKey(programId)
  )[0];
}

function deriveContributionPda(programId, roundPda, contributionId) {
  return PublicKey.findProgramAddressSync(
    [CONTRIBUTION_SEED, new PublicKey(roundPda).toBuffer(), u64Le(contributionId)],
    new PublicKey(programId)
  )[0];
}

// 64-char hex stays as-is; anything else (e.g. an email) is SHA-256 hashed.
function toDonorHashBytes(donor) {
  const s = String(donor || "");
  const hex = /^[0-9a-fA-F]{64}$/.test(s) ? s : crypto.createHash("sha256").update(s).digest("hex");
  return Array.from(Buffer.from(hex, "hex"));
}

// Unique-enough u64 id: milliseconds * 1000 + random 0..999 (fits in 2^63).
function newId() {
  return BigInt(Date.now()) * 1000n + BigInt(crypto.randomInt(1000));
}

function buildMockTx(prefix) {
  return `${prefix}_${Date.now()}_${crypto.randomBytes(4).toString("hex")}`;
}

class ThresholdFundClient {
  constructor(options = {}) {
    this.mode = options.mode || getMode();
    this.rpcUrl = options.rpcUrl || resolveRpcUrl();
    this.programId = options.programId ?? (process.env.SOLANA_PROGRAM_ID || "");
    let loaded = { wallet: null, error: null };
    if (options.wallet) loaded = { wallet: options.wallet, error: null };
    else if (this.mode === "devnet") loaded = loadKeypair();
    this.wallet = loaded.wallet;
    this.configError = loaded.error;
    if (this.mode === "devnet" && this.programId && !parsePublicKey(this.programId)) {
      this.configError = `SOLANA_PROGRAM_ID is not a valid public key: ${this.programId}`;
    }
    this._connection = null;
    this._program = null;
  }

  // Creating a Connection does no network I/O, but keep it lazy anyway.
  get connection() {
    if (!this._connection) this._connection = new Connection(this.rpcUrl, "confirmed");
    return this._connection;
  }

  isConfiguredForDevnet() {
    return Boolean(this.mode === "devnet" && this.wallet && this.programId && !this.configError);
  }

  missingConfigMessage() {
    if (this.configError) return this.configError;
    if (!this.programId) return "SOLANA_PROGRAM_ID is not set.";
    return "Devnet mode is not fully configured.";
  }

  // Anchor Program bound to SOLANA_PROGRAM_ID. Loaded lazily so mock mode
  // never loads @coral-xyz/anchor.
  program() {
    if (this._program) return this._program;
    const anchor = require("@coral-xyz/anchor");
    const idl = { ...loadIdl(), address: new PublicKey(this.programId).toBase58() };
    const provider = new anchor.AnchorProvider(this.connection, new anchor.Wallet(this.wallet), {
      commitment: "confirmed",
    });
    this._program = new anchor.Program(idl, provider);
    return this._program;
  }

  // A round can be referenced by its PDA address or by its numeric round id
  // (then the PDA is derived with this wallet as authority).
  resolveRoundPda(roundRef) {
    const s = String(roundRef);
    if (/^\d{1,20}$/.test(s)) {
      return deriveRoundPda(this.programId, this.wallet.publicKey, BigInt(s));
    }
    const asKey = s.length >= 32 ? parsePublicKey(s) : null;
    if (asKey) return asKey;
    throw new Error(`Round must be a PDA address or a numeric round id, got: ${roundRef}`);
  }

  _mock(prefix, fields) {
    const out = { status: "mock", txHash: buildMockTx(prefix), ...fields };
    if (this.mode === "devnet") out.warning = `Fell back to mock: ${this.missingConfigMessage()}`;
    return out;
  }

  async health() {
    if (this.mode === "mock") {
      return { ok: true, mode: "mock", rpcUrl: this.rpcUrl, message: "Blockchain client is running in mock mode." };
    }
    if (!this.isConfiguredForDevnet()) {
      return { ok: false, mode: "devnet", rpcUrl: this.rpcUrl, message: this.missingConfigMessage() };
    }
    try {
      const programKey = new PublicKey(this.programId);
      const [blockHeight, programInfo, lamports] = await Promise.all([
        this.connection.getBlockHeight("confirmed"),
        this.connection.getAccountInfo(programKey),
        this.connection.getBalance(this.wallet.publicKey),
      ]);
      const deployed = Boolean(programInfo && programInfo.executable);
      return {
        ok: deployed,
        mode: "devnet",
        rpcUrl: this.rpcUrl,
        programId: programKey.toBase58(),
        programDeployed: deployed,
        wallet: this.wallet.publicKey.toBase58(),
        lamports,
        blockHeight,
        message: deployed ? "Program is deployed." : "No executable program at SOLANA_PROGRAM_ID.",
      };
    } catch (err) {
      return { ok: false, mode: "devnet", rpcUrl: this.rpcUrl, message: `RPC error: ${err.message}` };
    }
  }

  // Builds (does not send) initialize_round. No network I/O.
  async buildInitializeRoundIx({ roundId, regionId, targetAmount, deadline, charityWallets, tranchePercentages }) {
    const { BN } = require("@coral-xyz/anchor");
    const authority = this.wallet.publicKey;
    const roundPda = deriveRoundPda(this.programId, authority, roundId);
    const ix = await this.program()
      .methods.initializeRound(
        new BN(roundId.toString()),
        regionId,
        new BN(targetAmount.toString()),
        new BN(deadline.toString()),
        charityWallets.map((w) => new PublicKey(w)),
        tranchePercentages
      )
      .accountsStrict({ fundingRound: roundPda, authority, systemProgram: SYSTEM_PROGRAM_ID })
      .instruction();
    return { ix, roundPda };
  }

  async initializeRound(regionId, targetAmount, deadline, charityWallets = [], options = {}) {
    const tranchePercentages = options.tranchePercentages || DEFAULT_TRANCHES;
    if (!this.isConfiguredForDevnet()) {
      return this._mock("init", {
        roundPda: buildMockTx("round"), regionId, targetAmount, deadline, charityWallets, tranchePercentages,
      });
    }
    if (!charityWallets.length) {
      throw new Error("initializeRound needs at least one charity wallet in devnet mode.");
    }
    const roundId = options.roundId != null ? BigInt(options.roundId) : newId();
    const { ix, roundPda } = await this.buildInitializeRoundIx({
      roundId, regionId, targetAmount, deadline, charityWallets, tranchePercentages,
    });
    const txHash = await this._send(ix);
    return {
      status: "confirmed", txHash, roundId: roundId.toString(), roundPda: roundPda.toBase58(),
      regionId, targetAmount, deadline, charityWallets, tranchePercentages,
    };
  }

  // Builds (does not send) record_contribution. No network I/O.
  async buildRecordContributionIx({ roundPda, contributionId, amount, donorHash }) {
    const { BN } = require("@coral-xyz/anchor");
    const contributionPda = deriveContributionPda(this.programId, roundPda, contributionId);
    const ix = await this.program()
      .methods.recordContribution(
        new BN(contributionId.toString()),
        new BN(amount.toString()),
        toDonorHashBytes(donorHash)
      )
      .accountsStrict({
        fundingRound: roundPda,
        authority: this.wallet.publicKey,
        contribution: contributionPda,
        systemProgram: SYSTEM_PROGRAM_ID,
      })
      .instruction();
    return { ix, contributionPda };
  }

  async recordContribution(roundRef, amount, donorHash) {
    if (!this.isConfiguredForDevnet()) {
      return this._mock("contrib", { roundId: roundRef, amount, donorHash });
    }
    const roundPda = this.resolveRoundPda(roundRef);
    const contributionId = newId();
    const { ix, contributionPda } = await this.buildRecordContributionIx({ roundPda, contributionId, amount, donorHash });
    const txHash = await this._send(ix);
    return {
      status: "confirmed", txHash, roundPda: roundPda.toBase58(),
      contributionId: contributionId.toString(), contributionPda: contributionPda.toBase58(), amount,
    };
  }

  async submitProgressReport(roundRef, progressReportHash) {
    if (!this.isConfiguredForDevnet()) {
      return this._mock("report", { roundId: roundRef, progressReportHash });
    }
    const roundPda = this.resolveRoundPda(roundRef);
    const ix = await this.buildAuthorityIx("submitProgressReport", [progressReportHash], roundPda);
    return { status: "confirmed", txHash: await this._send(ix), roundPda: roundPda.toBase58(), progressReportHash };
  }

  // Records the release of a tranche. When progressReportHash is given and the
  // tranche is not the first, the report is filed in the same transaction.
  // charityWallet and amount are informational only: the program computes the
  // tranche amount from the round's raised total and split.
  async disburse(roundRef, trancheIndex, charityWallet, amount, progressReportHash = "") {
    if (!this.isConfiguredForDevnet()) {
      return this._mock("disburse", { roundId: roundRef, trancheIndex, charityWallet, amount, progressReportHash });
    }
    const roundPda = this.resolveRoundPda(roundRef);
    const ixs = [];
    if (progressReportHash && Number(trancheIndex) > 0) {
      ixs.push(await this.buildAuthorityIx("submitProgressReport", [progressReportHash], roundPda));
    }
    ixs.push(await this.buildAuthorityIx("disburseTranche", [Number(trancheIndex)], roundPda));
    const txHash = await this._send(...ixs);
    return {
      status: "confirmed", txHash, roundPda: roundPda.toBase58(), trancheIndex: Number(trancheIndex), charityWallet, amount,
    };
  }

  async recordImpact(roundRef, preScore, postScore) {
    if (!this.isConfiguredForDevnet()) {
      return this._mock("impact", { roundId: roundRef, preScore, postScore });
    }
    const roundPda = this.resolveRoundPda(roundRef);
    const ix = await this.buildAuthorityIx("recordImpact", [Number(preScore), Number(postScore)], roundPda);
    return { status: "confirmed", txHash: await this._send(ix), roundPda: roundPda.toBase58(), preScore, postScore };
  }

  async getRound(roundRef) {
    if (!this.isConfiguredForDevnet()) {
      return { status: "mock", roundId: roundRef, raisedAmount: "0", roundStatus: "open" };
    }
    const roundPda = this.resolveRoundPda(roundRef);
    const acct = await this.program().account.fundingRound.fetch(roundPda);
    return {
      roundPda: roundPda.toBase58(),
      roundId: acct.roundId.toString(),
      regionId: acct.regionId,
      authority: acct.authority.toBase58(),
      targetAmount: acct.targetAmount.toString(),
      raisedAmount: acct.raisedAmount.toString(),
      deadline: acct.deadline.toNumber(),
      roundStatus: Object.keys(acct.status)[0],
      charityWallets: acct.charityWallets.map((w) => w.toBase58()),
      tranchePercentages: acct.tranchePercentages,
      trancheReleased: acct.trancheReleased,
      progressReports: acct.progressReports,
      progressReportHash: acct.progressReportHash,
      preScore: acct.preScore,
      postScore: acct.postScore,
    };
  }

  async getTransactionHistory(roundRef, limit = 20) {
    if (!this.isConfiguredForDevnet()) {
      return [{ signature: buildMockTx("sig"), roundId: roundRef, amount: 50, time: new Date().toISOString(), mode: "mock" }];
    }
    const roundPda = this.resolveRoundPda(roundRef);
    const sigs = await this.connection.getSignaturesForAddress(roundPda, { limit });
    return sigs.map((s) => ({
      signature: s.signature,
      roundPda: roundPda.toBase58(),
      slot: s.slot,
      time: s.blockTime ? new Date(s.blockTime * 1000).toISOString() : null,
      error: s.err ? JSON.stringify(s.err) : null,
      mode: "devnet",
    }));
  }

  // Builds an instruction whose accounts are just { fundingRound, authority }.
  async buildAuthorityIx(method, args, roundPda) {
    return this.program()
      .methods[method](...args)
      .accountsStrict({ fundingRound: new PublicKey(roundPda), authority: this.wallet.publicKey })
      .instruction();
  }

  async _send(...ixs) {
    const tx = new Transaction().add(...ixs);
    return this.program().provider.sendAndConfirm(tx, []);
  }
}

const HELP = `Usage: node client/interact.js <command> [args]
  health
  init-round [regionId] [targetAmount] [deadlineUnix] [charityWallet,...]
  record-contribution [round] [amount] [donor]
  report [round] [hash]
  disburse [round] [trancheIndex] [progressReportHash]
  impact [round] [preScore] [postScore]
  get-round [round]
  history [round]
"round" is a round PDA address or a numeric round id.`;

async function runCommand(argv, client = new ThresholdFundClient()) {
  const [command = "health", ...a] = argv;
  switch (command) {
    case "health":
      return client.health();
    case "init-round":
      return client.initializeRound(
        a[0] || "great_barrier_reef",
        Number(a[1] || 1000000),
        Number(a[2] || Math.floor(Date.now() / 1000) + 86400 * 30),
        a[3] ? a[3].split(",").filter(Boolean) : []
      );
    case "record-contribution":
      return client.recordContribution(a[0] || "demo-round", Number(a[1] || 50), a[2] || "demo@example.com");
    case "report":
      return client.submitProgressReport(
        a[0] || "demo-round",
        a[1] || crypto.createHash("sha256").update("report").digest("hex")
      );
    case "disburse":
      return client.disburse(a[0] || "demo-round", Number(a[1] || 0), null, null, a[2] || "");
    case "impact":
      return client.recordImpact(a[0] || "demo-round", Number(a[1] || 40), Number(a[2] || 70));
    case "get-round":
      return client.getRound(a[0] || "demo-round");
    case "history":
      return client.getTransactionHistory(a[0] || "demo-round");
    case "help":
    case "--help":
      return HELP;
    default:
      throw new Error(`Unknown command: ${command}\n${HELP}`);
  }
}

async function main(argv = process.argv.slice(2)) {
  try {
    const out = await runCommand(argv);
    console.log(typeof out === "string" ? out : JSON.stringify(out, null, 2));
    if (out && out.ok === false) process.exitCode = 1;
  } catch (err) {
    console.error(err && err.message ? err.message : String(err));
    process.exitCode = 1;
  }
}

if (require.main === module) {
  main();
}

module.exports = {
  ThresholdFundClient,
  runCommand,
  main,
  getMode,
  resolveRpcUrl,
  loadIdl,
  loadKeypair,
  deriveRoundPda,
  deriveContributionPda,
  toDonorHashBytes,
  buildMockTx,
  DEFAULT_TRANCHES,
};
