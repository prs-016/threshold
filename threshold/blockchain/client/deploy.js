// Checks that the environment is ready for devnet before/after `anchor deploy`.
// Usage: node client/deploy.js validate-env

const path = require("path");
require("dotenv").config({ path: path.resolve(__dirname, "../../.env") });

const { Connection, PublicKey } = require("@solana/web3.js");
const { loadKeypair, getMode, resolveRpcUrl } = require("./interact");

// Rough cost of one initialize_round + a few contributions on devnet.
const MIN_LAMPORTS = 10_000_000; // 0.01 SOL

function getConfig() {
  return {
    mode: getMode(),
    rpcUrl: resolveRpcUrl(),
    programId: process.env.SOLANA_PROGRAM_ID || "",
    keypairPath: process.env.SOLANA_KEYPAIR_PATH || "",
    inlineKeypair: Boolean((process.env.SOLANA_KEYPAIR || "").trim()),
  };
}

async function validateEnv(config = getConfig()) {
  const result = {
    mode: config.mode,
    rpcUrl: config.rpcUrl,
    programConfigured: Boolean(config.programId),
    keypairConfigured: Boolean(config.keypairPath || config.inlineKeypair),
  };

  if (config.mode === "mock") {
    return { ok: true, message: "Mock mode enabled. No on-chain credentials required.", ...result };
  }

  if (!config.programId || !result.keypairConfigured) {
    return {
      ok: false,
      message: "Devnet mode requires SOLANA_PROGRAM_ID and SOLANA_KEYPAIR_PATH (or SOLANA_KEYPAIR).",
      ...result,
    };
  }

  let programId;
  try {
    programId = new PublicKey(config.programId);
  } catch {
    return { ok: false, message: `SOLANA_PROGRAM_ID is not a valid public key: ${config.programId}`, ...result };
  }

  const { wallet, error } = loadKeypair(config.keypairPath);
  if (!wallet) return { ok: false, message: error, ...result };

  try {
    const connection = new Connection(config.rpcUrl, "confirmed");
    const [lamports, programInfo] = await Promise.all([
      connection.getBalance(wallet.publicKey),
      connection.getAccountInfo(programId),
    ]);
    const programDeployed = Boolean(programInfo && programInfo.executable);
    const problems = [];
    if (!programDeployed) problems.push("no executable program at SOLANA_PROGRAM_ID (run `anchor deploy`)");
    if (lamports < MIN_LAMPORTS) problems.push("wallet balance is low (run `solana airdrop 2`)");
    return {
      ok: problems.length === 0,
      message: problems.length ? `Devnet config needs attention: ${problems.join("; ")}.` : "Devnet configuration looks usable.",
      payer: wallet.publicKey.toBase58(),
      programId: programId.toBase58(),
      programDeployed,
      lamports,
      ...result,
    };
  } catch (err) {
    return { ok: false, message: `RPC error: ${err.message}`, ...result };
  }
}

async function main(argv = process.argv.slice(2)) {
  const command = argv[0] || "validate-env";
  try {
    if (command !== "validate-env") throw new Error(`Unknown command: ${command}`);
    const output = await validateEnv();
    console.log(JSON.stringify(output, null, 2));
    process.exitCode = output.ok ? 0 : 1;
  } catch (err) {
    console.error(err.message);
    process.exitCode = 1;
  }
}

if (require.main === module) {
  main();
}

module.exports = { validateEnv, getConfig, main };
