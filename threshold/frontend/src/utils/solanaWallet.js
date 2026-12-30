// Injected Solana wallet helpers for donor voting (Phantom-compatible providers).
// Only connect() and signMessage() are ever called: never signTransaction or
// anything that sends a transaction.

const B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";

/** Base58 (Bitcoin alphabet), as Solana uses for keys and signatures. */
export function base58Encode(bytes) {
  const input = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes || []);
  let zeros = 0;
  while (zeros < input.length && input[zeros] === 0) zeros += 1;
  const digits = [];
  for (let i = zeros; i < input.length; i += 1) {
    let carry = input[i];
    for (let j = 0; j < digits.length; j += 1) {
      carry += digits[j] << 8;
      digits[j] = carry % 58;
      carry = (carry / 58) | 0;
    }
    while (carry > 0) {
      digits.push(carry % 58);
      carry = (carry / 58) | 0;
    }
  }
  let out = "1".repeat(zeros);
  for (let k = digits.length - 1; k >= 0; k -= 1) out += B58_ALPHABET[digits[k]];
  return out;
}

/** The exact text the wallet signs; must match backend services/voting.py build_vote_message. */
export function buildVoteMessage({ proposalId, optionId, nonce, issued }) {
  for (const [name, value] of Object.entries({ proposalId, optionId, nonce, issued })) {
    if (!value || /[\r\n]/.test(String(value))) throw new Error(`${name} must be a non-empty single line`);
  }
  return `THRESHOLD vote\nproposal:${proposalId}\noption:${optionId}\nnonce:${nonce}\nissued:${issued}`;
}

/** The injected provider that can sign messages, or null. Phantom also sets window.phantom.solana. */
export function getInjectedProvider(win = typeof window !== "undefined" ? window : undefined) {
  if (!win) return null;
  const candidates = [win.phantom?.solana, win.solana];
  return candidates.find((p) => p && typeof p.connect === "function" && typeof p.signMessage === "function") || null;
}

function keyToString(key) {
  if (!key) return null;
  if (typeof key === "string") return key;
  if (typeof key.toBase58 === "function") return key.toBase58();
  return typeof key.toString === "function" ? key.toString() : null;
}

/** Ask the wallet to connect; resolves to the base58 public key. */
export async function connectWallet(provider) {
  const result = await provider.connect();
  const key = keyToString(result?.publicKey) || keyToString(provider.publicKey);
  if (!key) throw new Error("The wallet did not share a public key");
  return key;
}

/** Sign message (UTF-8) with signMessage only; resolves to the base58 signature. */
export async function signText(provider, message) {
  const encoded = new TextEncoder().encode(message);
  const result = await provider.signMessage(encoded, "utf8");
  const raw = result?.signature ?? result; // some wallets resolve to the bytes directly
  const bytes = raw instanceof Uint8Array ? raw : Array.isArray(raw) ? new Uint8Array(raw) : null;
  if (!bytes || bytes.length !== 64) throw new Error("The wallet returned no valid signature");
  return base58Encode(bytes);
}

export function shortKey(key) {
  return key && key.length > 10 ? `${key.slice(0, 4)}…${key.slice(-4)}` : key || "";
}
