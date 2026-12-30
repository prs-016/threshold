// Helpers for sponsor matching pools (GET /api/v1/matching/pools, backend/services/matching.py).
// Pool fields: id, sponsor_name, scope ("region" | "round"), region_id, round_id, ratio, ratio_label,
// cap_usd, matched_usd, remaining_usd, progress, starts_at, ends_at, seconds_left, phase, status, ...

export const PHASE_LABELS = {
  upcoming: "Starts soon",
  active: "Matching now",
  cap_reached: "Cap reached",
  ended: "Ended",
  closed: "Closed",
  settled: "Settled",
};

/** Phases a donor can still see on a round or region page. */
export const LIVE_PHASES = new Set(["upcoming", "active", "cap_reached"]);

export function phaseLabel(phase) {
  return PHASE_LABELS[phase] ?? "No data";
}

function num(value) {
  if (value == null || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

/** "$10", "$10.50", "$1,250" (exact, unlike the compact formatMoney). "No data" when missing. */
export function matchMoney(value) {
  const n = num(value);
  if (n == null) return "No data";
  const opts = Number.isInteger(Math.round(n * 100) / 100) ? { maximumFractionDigits: 0 } : { minimumFractionDigits: 2, maximumFractionDigits: 2 };
  return `$${n.toLocaleString("en-US", opts)}`;
}

/** Same rounding as the backend: donation x ratio to the cent, cut down to what is left of the cap. */
export function matchAmount(donation, ratio, remaining) {
  const d = num(donation);
  const r = num(ratio);
  const left = num(remaining);
  if (d == null || r == null || left == null || d <= 0 || r <= 0) return 0;
  const wanted = Math.round(d * r * 100) / 100;
  const cap = Math.floor(left * 100 + 1e-6) / 100;
  const amount = Math.min(wanted, cap);
  return amount > 0 ? amount : 0;
}

/** Pools that apply to a round: scoped to that round, or to its region. */
export function poolsForRound(pools, round) {
  if (!Array.isArray(pools) || !round) return [];
  const roundId = round.id ?? round.round_id;
  return pools.filter((p) =>
    p.scope === "region" ? Boolean(round.region_id) && p.region_id === round.region_id : p.round_id === roundId
  );
}

export function livePools(pools) {
  return (Array.isArray(pools) ? pools : []).filter((p) => LIVE_PHASES.has(p.phase));
}

/**
 * What active pools add to a donation now: { matched, total, lines: [{ pool, amount }] }.
 * An estimate: matches are made when a Solana Pay donation is paid, first come first served.
 */
export function quoteMatch(pools, amount) {
  const donation = num(amount);
  const lines = [];
  for (const pool of Array.isArray(pools) ? pools : []) {
    if (pool.phase !== "active") continue;
    const add = matchAmount(donation, pool.ratio, pool.remaining_usd);
    if (add > 0) lines.push({ pool, amount: add });
  }
  const matched = Math.round(lines.reduce((sum, l) => sum + l.amount, 0) * 100) / 100;
  return { matched, total: donation == null ? null : Math.round((donation + matched) * 100) / 100, lines };
}

function joinNames(names) {
  if (names.length <= 1) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** "Your $10 becomes $20 with Ocean Trust's match." or null when nothing applies. */
export function matchSentence(pools, amount) {
  const quote = quoteMatch(pools, amount);
  if (!quote.lines.length || quote.total == null) return null;
  const names = quote.lines.map((l) => `${l.pool.sponsor_name}'s`);
  const noun = quote.lines.length > 1 ? "matches" : "match";
  return `Your ${matchMoney(amount)} becomes ${matchMoney(quote.total)} with ${joinNames(names)} ${noun}.`;
}

/** Seconds until an ISO time, from `now` (ms). null when the time is missing or bad. */
export function secondsUntil(iso, now = Date.now()) {
  if (!iso) return null;
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return null;
  return Math.max(0, Math.floor((t - now) / 1000));
}

/** 3 days 4 h / 5 h 12 min / 9 min / under a minute. */
export function formatTimeLeft(seconds) {
  if (seconds == null || !Number.isFinite(seconds)) return "No data";
  if (seconds <= 0) return "Ended";
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (days > 0) return `${days} day${days === 1 ? "" : "s"}${hours ? ` ${hours} h` : ""} left`;
  if (hours > 0) return `${hours} h${minutes ? ` ${minutes} min` : ""} left`;
  if (minutes > 0) return `${minutes} min left`;
  return "Under a minute left";
}

/** The countdown for a pool: to its start when upcoming, to its end when live; null otherwise. */
export function poolTimeText(pool, now = Date.now()) {
  if (!pool) return null;
  if (pool.phase === "upcoming") {
    const s = secondsUntil(pool.starts_at, now);
    return s == null ? null : `Starts in ${formatTimeLeft(s).replace(/ left$/, "")}`;
  }
  if (pool.phase === "active" || pool.phase === "cap_reached") return formatTimeLeft(secondsUntil(pool.ends_at, now));
  return null;
}

export function poolProgress(pool) {
  const cap = num(pool?.cap_usd);
  const matched = num(pool?.matched_usd);
  if (cap == null || cap <= 0 || matched == null) return null;
  return Math.min(1, Math.max(0, matched / cap));
}

export function scopeLabel(pool) {
  if (!pool) return "";
  if (pool.scope === "round") return pool.round_title || pool.round_id || "One funding round";
  return pool.region_name ? `All rounds in ${pool.region_name}` : "All rounds in this region";
}

/** Query string for GET /api/v1/matching/pools. */
export function poolsQuery({ roundId, regionId } = {}) {
  const params = new URLSearchParams();
  if (roundId) params.set("round_id", roundId);
  else if (regionId) params.set("region_id", regionId);
  const q = params.toString();
  return q ? `?${q}` : "";
}
