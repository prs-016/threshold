import { useEffect, useState } from "react";
import { Clock, HeartHandshake } from "lucide-react";
import { Link } from "react-router-dom";

import { matchMoney, phaseLabel, poolProgress, poolTimeText, scopeLabel } from "../../utils/matching";

/** Re-render every `ms` so countdowns stay current. */
export function useNow(ms = 30_000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(id);
  }, [ms]);
  return now;
}

const PHASE_STYLES = {
  active: "border-teal-light/40 bg-teal/15 text-teal-light",
  upcoming: "border-white/20 bg-white/5 text-grey-light",
  cap_reached: "border-orange/40 bg-orange/10 text-orange",
};

/**
 * One pool's live progress: sponsor, ratio, matched so far of the cap, time left.
 * compact: a single dense row for round cards.
 */
export default function PoolProgress({ pool, compact = false, link = true }) {
  const now = useNow();
  const progress = poolProgress(pool);
  const timeText = poolTimeText(pool, now);
  const pct = progress == null ? null : Math.round(progress * 100);
  const phaseCls = PHASE_STYLES[pool.phase] ?? "border-white/15 bg-white/5 text-grey-mid";
  const title = (
    <span className="font-semibold text-white">
      {pool.sponsor_name} <span className="font-mono text-teal-light">{pool.ratio_label}</span> match
    </span>
  );

  return (
    <div
      className={`rounded-[18px] border border-teal-light/20 bg-teal/[0.06] ${compact ? "p-3" : "p-4"}`}
      data-testid="pool-progress"
      data-phase={pool.phase}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <div className="flex items-center gap-2">
          <HeartHandshake className="h-4 w-4 shrink-0 text-teal-light" aria-hidden="true" />
          {link ? (
            <Link to={`/matching/${encodeURIComponent(pool.id)}`} className="hover:underline">
              {title}
            </Link>
          ) : (
            title
          )}
        </div>
        <span className={`rounded-full border px-2 py-0.5 text-[10px] uppercase tracking-[0.16em] ${phaseCls}`}>
          {phaseLabel(pool.phase)}
        </span>
      </div>
      {!compact && <div className="mt-1 text-xs text-grey-mid">{scopeLabel(pool)}</div>}
      <div
        className="mt-3 h-2 overflow-hidden rounded-full bg-grey-dark/70"
        role="progressbar"
        aria-label={`${pool.sponsor_name} match used`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct ?? undefined}
      >
        {pct != null && <div className="h-full rounded-full bg-teal-light" style={{ width: `${Math.max(pct, 2)}%` }} />}
      </div>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-grey-light">
        <span data-testid="pool-matched">
          <span className="font-mono text-white">{matchMoney(pool.matched_usd)}</span> matched of{" "}
          <span className="font-mono">{matchMoney(pool.cap_usd)}</span>
        </span>
        {timeText && (
          <span className="inline-flex items-center gap-1" data-testid="pool-time-left">
            <Clock className="h-3 w-3" aria-hidden="true" />
            {timeText}
          </span>
        )}
      </div>
    </div>
  );
}
