import { CheckCircle2, ExternalLink, Zap } from "lucide-react";

import useRoundTriggers from "../../hooks/useRoundTriggers";
import { formatDate } from "../../utils/format";
import {
  decisionLabel,
  formatMetricValue,
  metricLabel,
  readingProgress,
  safeExplorer,
  shortWallet,
  triggerSentence,
} from "../../utils/triggers";

function ExplorerLink({ href, children, label }) {
  const url = safeExplorer(href);
  if (!url) return <span>{children}</span>;
  return (
    <a href={url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-teal-light hover:underline">
      {children}
      <ExternalLink className="h-3 w-3" aria-hidden="true" />
      <span className="sr-only">{label || "View on Solana Explorer (devnet)"}</span>
    </a>
  );
}

function LatestReading({ trigger }) {
  const reading = trigger.latest_reading;
  if (!reading) {
    return (
      <p className="text-sm text-grey-mid" data-testid="trigger-no-reading">
        Latest {metricLabel(trigger.metric)}: No data
      </p>
    );
  }
  const pct = readingProgress(reading.value, trigger.threshold);
  return (
    <div data-testid="trigger-reading">
      <p className="text-sm text-grey-light">
        Latest {metricLabel(trigger.metric)}:{" "}
        <span className="font-semibold text-white">{formatMetricValue(trigger.metric, reading.value)}</span> on{" "}
        {formatDate(reading.date)} · threshold {formatMetricValue(trigger.metric, trigger.threshold)}
        {trigger.crossed ? <span className="ml-2 font-semibold text-yellow">Crossed</span> : null}
      </p>
      {pct != null && (
        <div
          className="mt-2 h-2 w-full overflow-hidden rounded-full bg-white/10"
          role="meter"
          aria-label={`${metricLabel(trigger.metric)} relative to the trigger threshold`}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(pct)}
        >
          <div className={`h-full ${trigger.crossed ? "bg-yellow" : "bg-teal-light"}`} style={{ width: `${pct}%` }} />
        </div>
      )}
      {reading.source && <p className="mt-1 text-[11px] text-grey-mid">Source: {reading.source}</p>}
    </div>
  );
}

function TriggerStatus({ trigger }) {
  if (trigger.released) {
    return (
      <p className="inline-flex items-center gap-1 text-sm font-semibold text-teal-light" data-testid="trigger-released">
        <CheckCircle2 className="h-4 w-4" aria-hidden="true" /> Paid out
        {trigger.release_tx && (
          <>
            {" · "}
            <ExplorerLink href={trigger.release_explorer_url} label="View the payout transaction on Solana Explorer (devnet)">
              transaction
            </ExplorerLink>
          </>
        )}
      </p>
    );
  }
  if (!trigger.on_chain) {
    return <p className="text-xs text-grey-mid">Not on chain yet: the trigger is stored by the app but not set on the devnet program.</p>;
  }
  return (
    <p className="text-xs text-grey-mid">
      Set on Solana devnet ·{" "}
      <ExplorerLink href={trigger.trigger_explorer_url} label="View the trigger account on Solana Explorer (devnet)">
        trigger account
      </ExplorerLink>
      {trigger.escrow && (
        <>
          {" · "}
          <ExplorerLink href={trigger.escrow_explorer_url} label="View the escrow account on Solana Explorer (devnet)">
            escrow
          </ExplorerLink>
        </>
      )}
    </p>
  );
}

function CheckHistory({ checks }) {
  if (!checks?.length) {
    return (
      <p className="text-sm text-grey-mid" data-testid="trigger-no-checks">
        No checks yet. The oracle checks after each data ingestion run.
      </p>
    );
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-xs" data-testid="trigger-checks">
        <caption className="sr-only">Trigger checks, newest first</caption>
        <thead className="uppercase tracking-[0.14em] text-grey-mid">
          <tr>
            <th className="px-3 py-2 font-medium">Checked</th>
            <th className="px-3 py-2 font-medium">Reading</th>
            <th className="px-3 py-2 font-medium">Decision</th>
            <th className="px-3 py-2 font-medium">Transaction / reason</th>
          </tr>
        </thead>
        <tbody>
          {checks.map((c) => (
            <tr key={c.id} className="border-t border-grey-dark/60 text-grey-light">
              <td className="px-3 py-2">{formatDate(c.created_at, { withTime: true })}</td>
              <td className="px-3 py-2">
                {c.observed_value == null ? "No data" : `${formatMetricValue(c.metric, c.observed_value)} (${formatDate(c.observation_date)})`}
              </td>
              <td className="px-3 py-2 font-semibold text-white">{decisionLabel(c.decision)}</td>
              <td className="break-all px-3 py-2">
                {c.tx_signature && safeExplorer(c.explorer_url) ? (
                  <ExplorerLink href={c.explorer_url}>{shortWallet(c.tx_signature)}</ExplorerLink>
                ) : (
                  c.reason || "—"
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * Automatic payout panel for a round page. Renders nothing while loading, when
 * the API has no trigger data for the round, or when the round has no trigger.
 */
export default function TriggerPanel({ roundId }) {
  const { data, status, reload } = useRoundTriggers(roundId);
  if (status === "error") {
    return (
      <section className="rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-5" data-testid="trigger-error">
        <p className="text-sm text-grey-mid">
          Couldn&apos;t load the automatic payout.{" "}
          <button type="button" onClick={reload} className="text-teal-light underline">
            Retry
          </button>
        </p>
      </section>
    );
  }
  if (status !== "ready" || !data?.triggers?.length) return null;

  return (
    <section className="rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-5" data-testid="trigger-panel">
      <h2 className="mb-3 inline-flex items-center gap-1.5 text-xs uppercase tracking-[0.16em] text-grey-mid">
        <Zap className="h-3.5 w-3.5" aria-hidden="true" /> Automatic payout (devnet USDC)
      </h2>
      <div className="flex flex-col gap-4">
        {data.triggers.map((t) => (
          <div key={t.trigger_index} className="flex flex-col gap-2" data-testid="trigger-item">
            <p className="text-base font-semibold text-white">{triggerSentence(t)}</p>
            <p className="break-all font-mono text-[11px] text-grey-mid" title={t.ngo_wallet}>
              NGO wallet {t.ngo_wallet}
            </p>
            <LatestReading trigger={t} />
            <TriggerStatus trigger={t} />
          </div>
        ))}
        {!data.sending_enabled && (
          <p className="text-xs text-grey-mid" data-testid="trigger-dry-run">
            This deployment records crossings as &ldquo;would release&rdquo; and sends nothing (no oracle signer on devnet).
          </p>
        )}
        <div>
          <h3 className="mb-2 text-xs uppercase tracking-[0.14em] text-grey-mid">Checks</h3>
          <CheckHistory checks={data.checks} />
        </div>
      </div>
    </section>
  );
}
