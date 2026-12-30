import { Link } from "react-router-dom";

import { BriefBody, weekRange } from "../components/WeeklyBrief";
import { useApiResource } from "../hooks/useApiResource";

/** /brief: every region's newest weekly brief on one page. */
export default function BriefPage() {
  const { data, loading, error } = useApiResource({ endpoint: "/api/v1/briefs/latest" });
  const rows = Array.isArray(data) ? data : [];
  const withBrief = rows.filter((r) => r.brief);
  const weeks = [...new Set(withBrief.map((r) => r.brief.iso_week))].sort().reverse();

  return (
    <div className="mx-auto w-full max-w-5xl p-6 md:p-8">
      <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">Weekly brief</div>
      <h1 className="mt-2 text-3xl font-bold text-white">This week</h1>
      <p className="mt-3 max-w-3xl text-sm text-grey-mid">
        A short brief per region for each ISO week, written only from data THRESHOLD stored: the score and its change,
        heat stress, SST anomaly, CO₂, chlorophyll, the funding gap, open rounds, contributions and GDELT headlines.
        Numbers in brackets point to the sources under each brief.
        {weeks.length > 0 && ` Newest week: ${weeks[0]}.`}
      </p>

      {loading && <p className="mt-6 text-sm text-grey-mid">Loading briefs…</p>}
      {!loading && error && (
        <p className="mt-6 text-sm text-red-300" role="alert">
          The briefs could not be loaded.
        </p>
      )}
      {!loading && !error && withBrief.length === 0 && (
        <div className="mt-6 rounded-lg border border-grey-dark/70 bg-white/[0.03] p-5" data-testid="briefs-empty">
          <h2 className="font-semibold text-white">No briefs stored yet</h2>
          <p className="mt-2 text-sm text-grey-mid">
            An admin writes them each week with <code className="text-teal-light">POST /api/v1/admin/briefs/generate</code>{" "}
            (the scheduled workflow does this every Monday).
          </p>
        </div>
      )}

      <div className="mt-6 space-y-5">
        {rows.map((row) => (
          <article
            key={row.region_id}
            className="rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-5"
            data-testid="brief-card"
            aria-labelledby={`brief-${row.region_id}`}
          >
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 id={`brief-${row.region_id}`} className="text-xl font-semibold text-white">
                <Link to={`/region/${encodeURIComponent(row.region_id)}`} className="hover:text-teal-light">
                  {row.region_name}
                </Link>
              </h2>
              {row.brief && (
                <span className="font-mono text-xs text-grey-mid">
                  {row.brief.iso_week} · {weekRange(row.brief)}
                </span>
              )}
            </div>
            <div className="mt-3">
              {row.brief ? (
                <BriefBody brief={row.brief} />
              ) : (
                <p className="text-sm text-grey-mid">No brief stored for this region yet.</p>
              )}
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}
