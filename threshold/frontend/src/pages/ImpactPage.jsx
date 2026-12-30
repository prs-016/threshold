import { RefreshCw } from "lucide-react";

import { ImpactRoundCard } from "../components/Impact/ImpactParts";
import useImpact from "../hooks/useImpact";

export function ErrorState({ message, onRetry, testId = "impact-error" }) {
  return (
    <div className="rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-8 text-center" role="alert" data-testid={testId}>
      <p className="text-sm text-white">{message}</p>
      <p className="mt-1 text-xs text-grey-mid">Check that the backend is running and VITE_API_URL points at it.</p>
      <button
        type="button"
        onClick={onRetry}
        className="mt-4 inline-flex items-center gap-2 rounded-full border border-teal-light/40 px-4 py-1.5 text-sm text-teal-light hover:bg-teal/10"
      >
        <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" /> Try again
      </button>
    </div>
  );
}

export default function ImpactPage() {
  const { data, status, reload } = useImpact();
  const rounds = data?.rounds ?? [];

  return (
    <div className="mx-auto w-full max-w-7xl p-6 md:p-8">
      <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">Threshold Fund</div>
      <h1 className="mt-2 text-3xl font-bold text-white">Impact</h1>
      <p className="mt-3 max-w-3xl text-sm text-grey-mid">
        Every funding round, as the Threshold Solana program records it: money raised against the target, which of the
        three tranches have been released, the progress reports filed before each later tranche, and before/after impact
        scores once they are reported. A round carries the "Verified on Solana devnet" badge only when these values were
        read from its on-chain account.
      </p>
      {status === "ready" && data?.note && (
        <p className="mt-2 text-xs text-grey-mid" data-testid="impact-note">
          {data.note}
        </p>
      )}

      <div className="mt-6 flex flex-col gap-5">
        {status === "loading" && (
          <div className="p-8 text-center text-sm text-grey-mid" role="status">
            Loading rounds…
          </div>
        )}
        {status === "error" && <ErrorState message="Couldn't load the impact records." onRetry={reload} />}
        {status === "ready" && rounds.length === 0 && (
          <div
            className="rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-8 text-center text-sm text-grey-mid"
            data-testid="impact-empty"
          >
            No funding rounds yet. Rounds appear here once they are opened.
          </div>
        )}
        {status === "ready" && rounds.map((round) => <ImpactRoundCard key={round.round_id} round={round} />)}
      </div>
    </div>
  );
}
