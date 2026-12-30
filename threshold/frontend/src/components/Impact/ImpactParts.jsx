import { BadgeCheck, CheckCircle2, Circle, Database, ExternalLink, FileText, AlertTriangle } from "lucide-react";
import { Link } from "react-router-dom";

import { formatDate, formatMoney, titleCase } from "../../utils/format";
import {
  SOURCE_LABELS,
  explorerLink,
  formatStatus,
  isChainVerified,
  progressPercent,
  releasedCount,
  reportLink,
  shortHash,
} from "../../utils/impact";

/** "Verified on Solana devnet" only when the API read the round from chain. */
export function SourceBadge({ source }) {
  if (source === "chain") {
    return (
      <span
        data-testid="verified-badge"
        className="inline-flex items-center gap-1 rounded-full border border-teal-light/50 bg-teal/20 px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wider text-teal-light"
      >
        <BadgeCheck className="h-3.5 w-3.5" aria-hidden="true" /> {SOURCE_LABELS.chain}
      </span>
    );
  }
  const unavailable = source === "unavailable";
  const Icon = unavailable ? AlertTriangle : Database;
  return (
    <span
      data-testid="source-badge"
      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wider ${
        unavailable ? "border-yellow/40 bg-yellow/10 text-yellow" : "border-grey-mid/30 bg-white/5 text-grey-mid"
      }`}
    >
      <Icon className="h-3.5 w-3.5" aria-hidden="true" /> {SOURCE_LABELS[source] ?? "Unknown source"}
    </span>
  );
}

function TxLink({ hash, url, label = "View on Solana Explorer" }) {
  const href = explorerLink(url);
  if (!hash) return null;
  if (!href) {
    return (
      <span className="font-mono text-[11px] text-grey-mid" title={hash}>
        {shortHash(hash)}
      </span>
    );
  }
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      title={hash}
      className="inline-flex items-center gap-1 font-mono text-[11px] text-white hover:text-teal-light"
    >
      {shortHash(hash)}
      <ExternalLink className="h-3 w-3" aria-hidden="true" />
      <span className="sr-only">{label}</span>
    </a>
  );
}

export function RoundProgress({ raised, target }) {
  const pct = progressPercent(raised, target);
  return (
    <div>
      <div className="flex items-baseline justify-between text-sm">
        <span className="font-mono text-teal-light">{formatMoney(raised)}</span>
        <span className="text-xs text-grey-mid">of {formatMoney(target)}</span>
      </div>
      <div
        className="mt-2 h-2 w-full overflow-hidden rounded-full bg-white/10"
        role="progressbar"
        aria-label="Raised of target"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct == null ? undefined : Math.round(pct)}
      >
        <div className="h-full rounded-full bg-teal-light" style={{ width: `${pct ?? 0}%` }} />
      </div>
      <div className="mt-1 text-right text-[11px] text-grey-mid">{pct == null ? "No target" : `${Math.round(pct)}% raised`}</div>
    </div>
  );
}

export function TrancheTimeline({ tranches = [] }) {
  return (
    <ol className="flex flex-col gap-3 sm:flex-row sm:gap-2" aria-label="Tranche timeline">
      {tranches.map((step) => {
        const Icon = step.released ? CheckCircle2 : Circle;
        return (
          <li
            key={step.index}
            data-testid="tranche-step"
            data-released={step.released ? "true" : "false"}
            className={`flex-1 rounded-2xl border p-3 ${
              step.released ? "border-teal-light/40 bg-teal/10" : "border-grey-dark/70 bg-white/[0.02]"
            }`}
          >
            <div className="flex items-center gap-2 text-sm">
              <Icon className={`h-4 w-4 ${step.released ? "text-teal-light" : "text-grey-mid"}`} aria-hidden="true" />
              <span className="font-semibold text-white">Tranche {step.index}</span>
              <span className="text-xs text-grey-mid">{step.percentage}%</span>
            </div>
            <div className="mt-1 text-xs text-grey-mid">
              {step.released ? "Released" : "Not released"}
              {step.amount_usd != null && <span className="ml-1 font-mono text-grey-light">· {formatMoney(step.amount_usd)}</span>}
            </div>
            {step.tx_hash && (
              <div className="mt-1">
                <TxLink hash={step.tx_hash} url={step.explorer_url} />
              </div>
            )}
          </li>
        );
      })}
    </ol>
  );
}

export function ProgressReportList({ reports }) {
  const entries = reports?.reports ?? [];
  if (entries.length === 0) {
    return (
      <p className="text-sm text-grey-mid" data-testid="reports-empty">
        No progress reports filed yet.
      </p>
    );
  }
  return (
    <ul className="space-y-2">
      {entries.map((entry, i) => {
        const link = reportLink(entry);
        return (
          <li
            key={`${entry.report_number ?? "x"}-${entry.tx_hash ?? i}`}
            data-testid="report-entry"
            className="rounded-xl border border-grey-dark/70 bg-white/[0.02] p-3 text-xs"
          >
            <div className="flex flex-wrap items-center gap-2">
              <FileText className="h-3.5 w-3.5 text-grey-mid" aria-hidden="true" />
              <span className="font-semibold text-white">
                {entry.report_number ? `Report ${entry.report_number}` : "Report (off program)"}
              </span>
              {link && (
                <a href={link} target="_blank" rel="noopener noreferrer" className="text-teal-light hover:underline">
                  Open report
                </a>
              )}
              <TxLink hash={entry.tx_hash} url={entry.explorer_url} />
            </div>
            <div className="mt-1 break-all font-mono text-[11px] text-grey-light" title={entry.report_hash ?? undefined}>
              {entry.report_hash ? `Hash ${entry.report_hash}` : "Hash not recorded by this app"}
            </div>
            {entry.origin === "chain" && (
              <div className="mt-1 text-[11px] text-grey-mid">Counted on chain; filed outside this app's records.</div>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export function ImpactScoreView({ impact }) {
  if (!impact?.recorded) {
    return (
      <p className="text-sm text-grey-mid" data-testid="impact-not-reported">
        Not reported yet
      </p>
    );
  }
  const change = impact.change;
  return (
    <div data-testid="impact-scores" className="text-sm">
      <div className="flex flex-wrap items-baseline gap-4">
        <span>
          <span className="text-xs text-grey-mid">Before </span>
          <span className="font-mono text-white">{impact.pre_score}</span>
        </span>
        <span>
          <span className="text-xs text-grey-mid">After </span>
          <span className="font-mono text-white">{impact.post_score}</span>
        </span>
        {change != null && (
          <span className={`font-mono ${change >= 0 ? "text-teal-light" : "text-yellow"}`}>
            {change >= 0 ? "+" : ""}
            {change}
          </span>
        )}
      </div>
      <div className="mt-1 text-[11px] text-grey-mid">
        {impact.verified_on_chain ? "Recorded by the Solana program." : "Recorded in the app (not on the Solana program)."}
        {impact.tx_hash && (
          <span className="ml-2">
            <TxLink hash={impact.tx_hash} url={impact.explorer_url} />
          </span>
        )}
      </div>
    </div>
  );
}

export function ImpactRoundCard({ round }) {
  return (
    <article
      data-testid="impact-round"
      className="flex flex-col gap-4 rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-5"
    >
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="text-[11px] uppercase tracking-[0.2em] text-grey-mid">
            {round.region_name || titleCase(round.region_id)}
          </div>
          <h2 className="mt-1 text-lg font-semibold text-white">
            <Link to={`/impact/${encodeURIComponent(round.round_id)}`} className="hover:text-teal-light">
              {round.title || titleCase(round.round_id)}
            </Link>
          </h2>
          <div className="mt-1 text-xs text-grey-mid">
            {formatStatus(round.status)} · deadline {formatDate(round.deadline)} · {releasedCount(round)}/3 tranches
          </div>
        </div>
        <SourceBadge source={round.source} />
      </header>
      <RoundProgress raised={round.raised_usd} target={round.target_usd} />
      <TrancheTimeline tranches={round.tranches} />
      <div className="grid gap-4 md:grid-cols-2">
        <section>
          <h3 className="mb-2 text-xs uppercase tracking-[0.16em] text-grey-mid">
            Progress reports ({round.progress_reports?.count ?? 0})
          </h3>
          <ProgressReportList reports={round.progress_reports} />
        </section>
        <section>
          <h3 className="mb-2 text-xs uppercase tracking-[0.16em] text-grey-mid">Impact score</h3>
          <ImpactScoreView impact={round.impact} />
        </section>
      </div>
      {round.note && !isChainVerified(round) && (
        <p className="text-[11px] text-grey-mid" data-testid="round-note">
          {round.note}
        </p>
      )}
    </article>
  );
}
