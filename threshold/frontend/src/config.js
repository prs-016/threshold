// Single source of truth for build-time configuration.
// Vite inlines import.meta.env.VITE_* values at build time, so changing them
// requires a rebuild (see frontend/.env.example).

const DEV_API_URL = "http://localhost:8000";

/**
 * Work out the API base URL from a Vite env object.
 * - VITE_API_URL wins when set (trailing slashes are trimmed).
 * - In dev (and tests) we fall back to the local backend.
 * - In a production build with no value we warn and use same-origin ("")
 *   so a reverse proxy in front of the app can still route /api/v1.
 */
export function resolveApiUrl(env = {}, warn = console.warn) {
  const raw = typeof env.VITE_API_URL === "string" ? env.VITE_API_URL.trim() : "";
  if (raw) {
    return raw.replace(/\/+$/, "");
  }
  if (env.PROD) {
    warn(
      "[threshold] VITE_API_URL is not set for this production build; " +
        "API requests will go to the same origin. Set VITE_API_URL and rebuild."
    );
    return "";
  }
  return DEV_API_URL;
}

/** Test mode only: the backend refuses live secret keys, so only pk_test_ keys are accepted here. */
export function resolveStripeKey(env = {}) {
  const raw = typeof env.VITE_STRIPE_PUBLISHABLE_KEY === "string" ? env.VITE_STRIPE_PUBLISHABLE_KEY.trim() : "";
  if (!/^pk_test_[A-Za-z0-9]+$/.test(raw) || raw.includes("placeholder")) {
    return "";
  }
  return raw;
}

const ENV = import.meta.env ?? {};

export const API_URL = resolveApiUrl(ENV);
export const STRIPE_PUBLISHABLE_KEY = resolveStripeKey(ENV);
export const HAS_STRIPE = STRIPE_PUBLISHABLE_KEY !== "";
export const SOLANA_CLUSTER = "devnet";

/** Join the API base and a path that starts with "/". */
export function apiUrl(path = "") {
  return `${API_URL}${path.startsWith("/") ? path : `/${path}`}`;
}

/** Solana signatures are base58 strings, typically 87-88 characters long. */
export function isSolanaSignature(value) {
  return typeof value === "string" && /^[1-9A-HJ-NP-Za-km-z]{64,90}$/.test(value);
}

export function solanaExplorerTxUrl(signature) {
  return `https://explorer.solana.com/tx/${encodeURIComponent(signature)}?cluster=${SOLANA_CLUSTER}`;
}
