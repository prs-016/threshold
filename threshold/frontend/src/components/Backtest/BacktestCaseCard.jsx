import { useEffect, useState } from "react";

import { api } from "../../utils/api";
import { leadText, STATUS_LABELS } from "../../utils/backtest";
import { formatDate, formatNumber, safeHttpUrl } from "../../utils/format";
import BacktestChart from "./BacktestChart";

function Lead({ label, crossing, status, tone }) {
  return (
    <div className="rounded border border-grey-dark/60 p-3">
      <div className={`text-[11px] uppercase tracking-wider ${tone}`}>{label}</div>
      <div className="mt-1 text-sm font-semibold text-white">{leadText(crossing, status)}</div>
      {crossing?.crossed && <div className="mt-0.5 text-xs text-grey-mid">first {formatDate(crossing.first_crossed)}</div>}
    </div>
  );
}

/** One event: lead times, peak DHW and (once loaded) the daily chart. */
export default function BacktestCaseCard({ summary }) {
  const hasHistory = summary.status !== "no_history";
  const [detail, setDetail] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!hasHistory) return undefined;
    let active = true;
    api.getBacktestCase(summary.case_id).then(
      (body) => active && setDetail(body),
      (err) => active && setError(err)
    );
    return () => {
      active = false;
    };
  }, [summary.case_id, hasHistory]);

  const sourceUrl = safeHttpUrl(summary.source_url);
  return (
    <article className="rounded-lg border border-grey-dark bg-grey-dark/20 p-5" aria-labelledby={`bt-${summary.case_id}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 id={`bt-${summary.case_id}`} className="text-lg font-bold text-white">
            {summary.event_name}
          </h2>
          <div className="text-xs text-grey-mid">
            {summary.region_name ?? summary.region_id} · onset {formatDate(summary.onset_date)}
            {summary.date_precision === "month" ? " (month precision)" : ""}
          </div>
        </div>
        <span className="rounded-full border border-grey-mid/40 px-2 py-0.5 text-[11px] text-grey-mid">
          {STATUS_LABELS[summary.status] ?? summary.status}
        </span>
      </div>

      <div className="mt-4 grid gap-3 sm:grid-cols-3">
        <Lead label={`Watch (score ≥ ${summary.watch?.threshold ?? 5})`} crossing={summary.watch} status={summary.status} tone="text-yellow" />
        <Lead
          label={`Critical (score ≥ ${summary.critical?.threshold ?? 7})`}
          crossing={summary.critical}
          status={summary.status}
          tone="text-red-alert"
        />
        <div className="rounded border border-grey-dark/60 p-3">
          <div className="text-[11px] uppercase tracking-wider text-orange">Peak DHW</div>
          <div className="mt-1 text-sm font-semibold text-white">
            {formatNumber(summary.peak_dhw, 1, { empty: "No data", suffix: " °C-weeks" })}
          </div>
          {summary.peak_dhw_date && <div className="mt-0.5 text-xs text-grey-mid">{formatDate(summary.peak_dhw_date)}</div>}
        </div>
      </div>

      {summary.message && <p className="mt-3 text-xs text-yellow">{summary.message}</p>}

      {hasHistory && (
        <div className="mt-4">
          {detail ? (
            <BacktestChart caseData={detail} />
          ) : error ? (
            <p className="text-xs text-red-alert">Could not load the daily series.</p>
          ) : (
            <p className="text-xs text-grey-mid">Loading the daily series…</p>
          )}
          <div className="mt-2 flex flex-wrap gap-4 text-[11px] text-grey-mid">
            <span><span className="text-teal-light">━</span> Score (0-10)</span>
            <span><span className="text-orange">━</span> DHW (°C-weeks)</span>
            <span><span className="text-yellow">●</span> watch crossing</span>
            <span><span className="text-red-alert">●</span> critical crossing</span>
          </div>
        </div>
      )}

      <dl className="mt-4 grid gap-x-4 gap-y-1 text-xs text-grey-mid sm:grid-cols-2">
        <div>
          <dt className="inline">Days with data: </dt>
          <dd className="inline">
            {summary.days_with_data} of {summary.days_expected}
          </dd>
        </div>
        <div>
          <dt className="inline">Mean coverage: </dt>
          <dd className="inline">
            {summary.mean_coverage == null ? "No data" : `${Math.round(summary.mean_coverage * 100)}% of the score's weight`}
          </dd>
        </div>
        <div className="sm:col-span-2">
          <dt className="inline">Event date source: </dt>
          <dd className="inline">
            {sourceUrl ? (
              <a href={sourceUrl} target="_blank" rel="noreferrer" className="text-teal-light underline">
                {summary.source}
              </a>
            ) : (
              summary.source
            )}
            {summary.onset_basis ? ` — ${summary.onset_basis}` : ""}
          </dd>
        </div>
      </dl>
    </article>
  );
}
