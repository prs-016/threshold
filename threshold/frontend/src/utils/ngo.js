// NGO portal client: sign-up, wallet-signed sign-in, dashboard and admin review.
//
// The dashboard session token lives only in sessionStorage (this tab; gone when
// the tab closes, cleared on "Sign out"). It is sent as an Authorization:
// Bearer header and is never put in a URL, a cookie, localStorage or a log line.
// The wallet is only ever asked to connect() and signMessage(): nothing is sent
// on chain.
import { API_URL } from "../config";
import { ApiError, request } from "./api";
import { adminRequest } from "./adminApi";

export const NGO_SESSION_KEY = "threshold.ngoSession";
export const MAX_REGIONS = 8;
export const MAX_DESCRIPTION = 1000;

const enc = encodeURIComponent;

function storage() {
  try {
    return typeof window !== "undefined" ? window.sessionStorage : null;
  } catch {
    return null; // storage blocked (privacy mode)
  }
}

/** The stored session ({token, expires_at, ngo_id}) while it has not expired, else null. */
export function getNgoSession(now = Date.now()) {
  const raw = storage()?.getItem(NGO_SESSION_KEY);
  if (!raw) return null;
  try {
    const session = JSON.parse(raw);
    const expires = Date.parse(session?.expires_at);
    if (!session?.token || !Number.isFinite(expires) || expires <= now) {
      clearNgoSession();
      return null;
    }
    return session;
  } catch {
    clearNgoSession();
    return null;
  }
}

export function setNgoSession({ token, expires_at, ngo_id }) {
  storage()?.setItem(NGO_SESSION_KEY, JSON.stringify({ token, expires_at, ngo_id }));
}

export function clearNgoSession() {
  storage()?.removeItem(NGO_SESSION_KEY);
}

// ── signed messages (must match backend services/ngos.py) ───────────────────

function line(name, value) {
  if (!value || /[\r\n]/.test(String(value))) throw new Error(`${name} must be a non-empty single line`);
  return String(value);
}

/** "123456789" or "12-3456789" -> "12-3456789"; null when it is not 9 digits. */
export function normalizeEin(value) {
  const digits = String(value || "").replace(/\D/g, "");
  return digits.length === 9 ? `${digits.slice(0, 2)}-${digits.slice(2)}` : null;
}

export function buildRegistrationMessage({ ein, wallet, nonce, issued }) {
  return [
    "THRESHOLD NGO registration",
    `ein:${line("ein", ein)}`,
    `wallet:${line("wallet", wallet)}`,
    `nonce:${line("nonce", nonce)}`,
    `issued:${line("issued", issued)}`,
  ].join("\n");
}

export function buildSignInMessage({ wallet, nonce, issued }) {
  return ["THRESHOLD NGO sign-in", `wallet:${line("wallet", wallet)}`, `nonce:${line("nonce", nonce)}`, `issued:${line("issued", issued)}`].join(
    "\n"
  );
}

// ── form checks (mirror the backend; the server checks again) ───────────────

export function isHttpUrl(value) {
  const text = String(value || "").trim();
  if (!text || text.length > 300 || /\s/.test(text)) return false;
  try {
    const url = new URL(text);
    return (url.protocol === "http:" || url.protocol === "https:") && url.hostname.includes(".");
  } catch {
    return false;
  }
}

export function validateNgoForm({ legal_name, ein, website, regions, contact_email, description }) {
  const errors = {};
  const name = String(legal_name || "").trim();
  if (name.length < 3 || name.length > 200) errors.legal_name = "Legal name must be 3 to 200 characters.";
  if (!normalizeEin(ein)) errors.ein = "EIN must have 9 digits, like 12-3456789.";
  if (!isHttpUrl(website)) errors.website = "Website must be an http(s) address, like https://example.org.";
  const picked = Array.isArray(regions) ? regions : [];
  if (picked.length < 1 || picked.length > MAX_REGIONS) errors.regions = `Pick 1 to ${MAX_REGIONS} regions.`;
  const email = String(contact_email || "").trim();
  if (email && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) errors.contact_email = "That email address does not look right.";
  if (String(description || "").length > MAX_DESCRIPTION) errors.description = `Description must be at most ${MAX_DESCRIPTION} characters.`;
  return errors;
}

// ── API ─────────────────────────────────────────────────────────────────────

function sessionRequest(path, options = {}, session = getNgoSession()) {
  const { headers, ...rest } = options;
  return request(path, { ...rest, headers: { ...(headers || {}), Authorization: `Bearer ${session?.token || ""}` } });
}

const post = (path, payload) => request(path, { method: "POST", body: JSON.stringify(payload) });
const adminPost = (path, payload) =>
  adminRequest(path, { method: "POST", ...(payload !== undefined ? { body: JSON.stringify(payload) } : {}) });

export const ngoApi = {
  getNonce: () => request("/api/v1/ngos/nonce"),
  register: (payload) => post("/api/v1/ngos/register", payload),
  signIn: (payload) => post("/api/v1/ngos/session", payload),
  list: (regionId) => request(`/api/v1/ngos${regionId ? `?region_id=${enc(regionId)}` : ""}`),
  get: (id) => request(`/api/v1/ngos/${enc(id)}`),
  me: () => sessionRequest("/api/v1/ngos/me"),
  dashboard: () => sessionRequest("/api/v1/ngos/me/dashboard"),
  update: (payload) => sessionRequest("/api/v1/ngos/me", { method: "PATCH", body: JSON.stringify(payload) }),

  // Admin review (X-Admin-Token from the /admin page's sessionStorage).
  adminList: () => adminRequest("/api/v1/admin/ngos"),
  adminRecheck: (id) => adminPost(`/api/v1/admin/ngos/${enc(id)}/recheck`),
  adminApprove: (id) => adminPost(`/api/v1/admin/ngos/${enc(id)}/approve`, {}),
  adminReject: (id, reason) => adminPost(`/api/v1/admin/ngos/${enc(id)}/reject`, { reason: reason || null }),
  adminRevoke: (id, reason) => adminPost(`/api/v1/admin/ngos/${enc(id)}/revoke`, { reason: reason || null }),
};

/** Fetch the signed-in NGO's donations CSV (with the bearer header) and save it as a file. */
export async function downloadDonationsCsv(session = getNgoSession(), { fetchImpl = fetch, doc = document } = {}) {
  const path = "/api/v1/ngos/me/donations.csv";
  const response = await fetchImpl(`${API_URL}${path}`, {
    headers: { Accept: "text/csv", Authorization: `Bearer ${session?.token || ""}` },
  });
  if (!response.ok) {
    let detail;
    try {
      detail = (await response.json())?.detail;
    } catch {
      // not JSON
    }
    throw new ApiError(typeof detail === "string" ? detail : `Download failed: ${response.status}`, { status: response.status, path, detail });
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  try {
    const a = doc.createElement("a");
    a.href = url;
    a.download = `threshold-${session?.ngo_id || "ngo"}-donations.csv`;
    doc.body.appendChild(a);
    a.click();
    a.remove();
  } finally {
    URL.revokeObjectURL(url);
  }
  return blob;
}

export const STATUS_LABEL = {
  pending: "Pending review",
  verified: "Verified",
  rejected: "Rejected",
  revoked: "Revoked",
};

export const KIND_LABEL = {
  solana_pay: "Solana Pay",
  round_contribution: "Round contribution",
};
