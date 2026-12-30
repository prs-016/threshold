import { ArrowLeft, ExternalLink } from "lucide-react";
import { Link, useParams } from "react-router-dom";

import {
  ImpactScoreView,
  ProgressReportList,
  RoundProgress,
  SourceBadge,
  TrancheTimeline,
} from "../components/Impact/ImpactParts";
import TriggerPanel from "../components/Impact/TriggerPanel";
import useImpact from "../hooks/useImpact";
import useMatchingPools from "../hooks/useMatchingPools";
import MatchingPoolStrip from "../components/Matching/MatchingPoolStrip";
import { livePools } from "../utils/matching";
import { formatDate, titleCase } from "../utils/format";
import { explorerLink, formatStatus } from "../utils/impact";
import { LedgerRow } from "./LedgerPage";
import { ErrorState } from "./ImpactPage";
import { normalizeLedgerRow } from "../utils/ledger";

function Section({ title, children }) {
  return (
    <section className="rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-5">
      <h2 className="mb-3 text-xs uppercase tracking-[0.16em] text-grey-mid">{title}</h2>
      {children}
    </section>
  );
}

function ChainDetails({ round }) {
  const chain = round.chain;
  if (!chain) {
    return <p className="text-sm text-grey-mid">No on-chain account is linked to this round in this deployment.</p>;
  }
  const accountLink = explorerLink(chain.explorer_url);
  return (
    <dl className="grid gap-2 text-xs sm:grid-cols-[10rem_1fr]">
      <dt className="text-grey-mid">Round account</dt>
      <dd className="break-all font-mono text-grey-light">
        {accountLink ? (
          <a href={accountLink} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 hover:text-teal-light">
            {chain.round_pda}
            <ExternalLink className="h-3 w-3" aria-hidden="true" />
            <span className="sr-only">View account on Solana Explorer</span>
          </a>
        ) : (
          chain.round_pda
        )}
      </dd>
      <dt className="text-grey-mid">Program</dt>
      <dd className="break-all font-mono text-grey-light">{chain.program_id}</dd>
      <dt className="text-grey-mid">Authority</dt>
      <dd className="break-all font-mono text-grey-light">{chain.authority}</dd>
      {chain.fetched_at && (
        <>
          <dt className="text-grey-mid">Read at</dt>
          <dd className="text-grey-light">{formatDate(chain.fetched_at, { withTime: true })}</dd>
        </>
      )}
    </dl>
  );
}

export default function ImpactRoundPage() {
  const { roundId } = useParams();
  const { data: round, status, reload } = useImpact(roundId);
  const { pools: matchingPools } = useMatchingPools({ roundId });

  return (
    <div className="mx-auto w-full max-w-5xl p-6 md:p-8">
      <Link to="/impact" className="inline-flex items-center gap-1 text-xs text-grey-mid hover:text-white">
        <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" /> All rounds
      </Link>

      {status === "loading" && (
        <div className="p-8 text-center text-sm text-grey-mid" role="status">
          Loading round…
        </div>
      )}
      {status === "not_found" && (
        <div className="mt-6 rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-8 text-center text-sm text-grey-mid" data-testid="impact-not-found">
          No funding round with this id.
        </div>
      )}
      {status === "error" && (
        <div className="mt-6">
          <ErrorState message="Couldn't load this round." onRetry={reload} />
        </div>
      )}

      {status === "ready" && round && (
        <div className="mt-4 flex flex-col gap-5">
          <header className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">{round.region_name || titleCase(round.region_id)}</div>
              <h1 className="mt-2 text-3xl font-bold text-white">{round.title || titleCase(round.round_id)}</h1>
              <div className="mt-1 text-xs text-grey-mid">
                {formatStatus(round.status)} · deadline {formatDate(round.deadline)}
              </div>
            </div>
            <SourceBadge source={round.source} />
          </header>
          {round.note && (
            <p className="text-xs text-grey-mid" data-testid="round-note">
              {round.note}
            </p>
          )}

          <Section title="Raised">
            <RoundProgress raised={round.raised_usd} target={round.target_usd} />
          </Section>
          {livePools(matchingPools).length > 0 && (
            <Section title="Sponsor matching">
              <MatchingPoolStrip pools={matchingPools} title={null} />
            </Section>
          )}
          <Section title="Tranches">
            <TrancheTimeline tranches={round.tranches} />
          </Section>
          <TriggerPanel roundId={round.round_id || roundId} />
          <div className="grid gap-5 md:grid-cols-2">
            <Section title={`Progress reports (${round.progress_reports?.count ?? 0})`}>
              <ProgressReportList reports={round.progress_reports} />
            </Section>
            <Section title="Impact score">
              <ImpactScoreView impact={round.impact} />
            </Section>
          </div>
          <Section title="Charity wallets">
            {round.charity_wallets?.length ? (
              <ul className="space-y-1 font-mono text-xs text-grey-light">
                {round.charity_wallets.map((w) => (
                  <li key={w} className="break-all" title={w}>
                    {w}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-grey-mid">No data (charity wallets are only known for rounds read from chain).</p>
            )}
          </Section>
          <Section title="On chain">
            <ChainDetails round={round} />
          </Section>
          <Section title={`Ledger records (${round.ledger?.length ?? 0})`}>
            {round.ledger?.length ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="text-xs uppercase tracking-[0.16em] text-grey-mid">
                    <tr>
                      <th className="px-4 py-2 font-medium">Kind</th>
                      <th className="px-4 py-2 font-medium">Round</th>
                      <th className="px-4 py-2 font-medium">Amount</th>
                      <th className="px-4 py-2 font-medium">Record</th>
                      <th className="px-4 py-2 font-medium">Transaction</th>
                      <th className="px-4 py-2 font-medium">Time</th>
                    </tr>
                  </thead>
                  <tbody>
                    {round.ledger.map((row, i) => (
                      <LedgerRow key={row.tx_hash || i} row={normalizeLedgerRow(row)} />
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="text-sm text-grey-mid" data-testid="ledger-empty">
                No contributions or disbursements recorded for this round yet.
              </p>
            )}
          </Section>
        </div>
      )}
    </div>
  );
}
