import { request } from "./api";

// Data fingerprints (backend/services/data_attestation.py, docs/verification.rst).
// Everything here redoes the server's hashing in the browser with the Web Crypto API.

export const ATTESTATION_PATH = "/api/v1/attestations";
const SAFE_TEXT = /^[A-Za-z0-9_.:-]{1,128}$/;
const DECIMALS = 6n;
const SCALE = 10n ** DECIMALS;

/**
 * A stored float as fixed 6-decimal text, rounded half to even from its exact
 * binary value (the same digits Python's Decimal gives); "null" when missing.
 */
export function formatNumber(value) {
  if (value === null || value === undefined || typeof value === "boolean") return "null";
  if (typeof value === "string" && value.trim() === "") return "null";
  const num = Number(value);
  if (!Number.isFinite(num)) return "null";
  const view = new DataView(new ArrayBuffer(8));
  view.setFloat64(0, num);
  const hi = view.getUint32(0);
  const lo = view.getUint32(4);
  const negative = hi >>> 31 === 1;
  const expBits = (hi >>> 20) & 0x7ff;
  let mantissa = (BigInt(hi & 0xfffff) << 32n) | BigInt(lo);
  let exp;
  if (expBits === 0) {
    exp = -1074; // subnormal
  } else {
    mantissa |= 1n << 52n;
    exp = expBits - 1075;
  }
  const scaled = mantissa * SCALE; // value * 10^6 = scaled * 2^exp
  let q;
  if (exp >= 0) {
    q = scaled << BigInt(exp);
  } else {
    const den = 1n << BigInt(-exp);
    q = scaled / den;
    const twice = (scaled % den) * 2n;
    if (twice > den || (twice === den && (q & 1n) === 1n)) q += 1n;
  }
  const digits = q.toString().padStart(Number(DECIMALS) + 1, "0");
  const text = `${digits.slice(0, -6)}.${digits.slice(-6)}`;
  return negative && q !== 0n ? `-${text}` : text;
}

function safeText(value) {
  const s = String(value ?? "");
  if (!SAFE_TEXT.test(s)) throw new Error(`Unsupported characters in "${s}"`);
  return JSON.stringify(s);
}

function object(fields) {
  return `{${Object.keys(fields)
    .sort()
    .map((key) => `${JSON.stringify(key)}:${fields[key]}`)
    .join(",")}}`;
}

/** Canonical row text: sorted keys, no whitespace, numbers with 6 decimals. */
export function canonicalRow(source, regionId, date, values, columns) {
  const fields = { source: safeText(source), region_id: safeText(regionId), date: safeText(String(date ?? "").slice(0, 10)) };
  for (const col of columns) fields[col] = formatNumber(values?.[col]);
  return object(fields);
}

export function canonicalSummary(source, regionId, root, rowCount) {
  return object({
    source: safeText(source),
    region_id: safeText(regionId),
    root: safeText(root),
    row_count: String(Math.trunc(Number(rowCount))),
  });
}

export function toHex(bytes) {
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export function fromHex(hex) {
  if (!/^[0-9a-fA-F]{64}$/.test(hex ?? "")) throw new Error("Expected a 64-character hex hash");
  return Uint8Array.from(hex.match(/../g), (h) => parseInt(h, 16));
}

async function sha256(...parts) {
  const size = parts.reduce((n, p) => n + p.length, 0);
  const data = new Uint8Array(size);
  let at = 0;
  for (const p of parts) {
    data.set(p, at);
    at += p.length;
  }
  const subtle = globalThis.crypto?.subtle;
  if (!subtle) throw new Error("This browser has no Web Crypto API");
  return new Uint8Array(await subtle.digest("SHA-256", data));
}

const utf8 = (s) => new TextEncoder().encode(s);

export const leafHash = (canonical) => sha256(Uint8Array.of(0), utf8(canonical));
export const nodeHash = (left, right) => sha256(Uint8Array.of(1), left, right);
export const runLeafHash = (summary) => sha256(Uint8Array.of(2), utf8(summary));

/** Walk a proof path ({side, hash} steps from the leaf up) and return the root bytes. */
export async function rootFromProof(leaf, proof = []) {
  let h = leaf;
  for (const step of proof) {
    const sibling = fromHex(step.hash);
    if (step.side === "left") h = await nodeHash(sibling, h);
    else if (step.side === "right") h = await nodeHash(h, sibling);
    else throw new Error('Proof steps need side "left" or "right"');
  }
  return h;
}

/**
 * Check a /attestations/proof answer in the browser: the reading as served now
 * must hash into the attestation root, and that root into the run root.
 */
export async function checkProof(proof) {
  const { source, region_id: regionId, date, columns = [] } = proof;
  const result = {
    hasCurrent: proof.current_values != null,
    canonical: null,
    leaf: null,
    computedRoot: null,
    rootMatches: false,
    matchesAttested: false,
    runRootMatches: false,
  };
  if (result.hasCurrent) {
    result.canonical = canonicalRow(source, regionId, date, proof.current_values, columns);
    result.matchesAttested = result.canonical === proof.canonical;
    const leaf = await leafHash(result.canonical);
    result.leaf = toHex(leaf);
    result.computedRoot = toHex(await rootFromProof(leaf, proof.proof));
    result.rootMatches = result.computedRoot === proof.root;
  }
  const att = proof.attestation ?? {};
  const runLeaf = await runLeafHash(canonicalSummary(source, regionId, proof.root, att.row_count));
  result.runRootMatches = toHex(await rootFromProof(runLeaf, proof.run_proof)) === proof.run?.run_root;
  result.valid = result.rootMatches && result.runRootMatches;
  return result;
}

export const attestationApi = {
  runs: (limit = 5) => request(`${ATTESTATION_PATH}/runs?limit=${encodeURIComponent(limit)}`),
  latestRun: () => request(`${ATTESTATION_PATH}/runs/latest`),
  proof: ({ source, region, date, runId }) => {
    const params = new URLSearchParams({ source, region, date });
    if (runId) params.set("run_id", runId);
    return request(`${ATTESTATION_PATH}/proof?${params.toString()}`);
  },
};
