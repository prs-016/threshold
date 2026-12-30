import { BacktestCaseCard } from "../components/Backtest";
import useBacktest from "../hooks/useBacktest";
import { formatDate } from "../utils/format";

export default function BacktestPage() {
  const { body, cases, historyAvailable, loading, error } = useBacktest();
  return (
    <div className="mx-auto w-full max-w-7xl p-6 md:p-8">
      <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">Backtest</div>
      <h1 className="mt-2 text-3xl font-bold text-white">How much warning would THRESHOLD have given?</h1>
      <p className="mt-3 max-w-3xl text-sm text-grey-mid">
        For past coral bleaching events, the score is recomputed day by day from NOAA Coral Reef Watch station history.
        Each card shows when the score first reached the watch (5) and critical (7) levels in the{" "}
        {body?.window_days ?? 180} days before the reported onset, and the peak heat stress.
      </p>

      {loading && <p className="mt-6 text-sm text-grey-mid">Loading backtest…</p>}
      {!loading && error && (
        <p className="mt-6 text-sm text-red-alert" role="alert">
          The backtest could not be loaded.
        </p>
      )}

      {!loading && !error && body && !historyAvailable && (
        <div className="mt-6 rounded-lg border border-yellow/40 bg-yellow/5 p-5" data-testid="backtest-empty">
          <h2 className="font-semibold text-white">Run the backtest ingest</h2>
          <p className="mt-2 text-sm text-grey-mid">
            No Coral Reef Watch station history is stored yet, so there are no lead times to show. An admin can run{" "}
            <code className="text-teal-light">POST /api/v1/admin/ingest?backtest=true</code> or set{" "}
            <code className="text-teal-light">INGEST_BACKTEST_HISTORY=1</code>.
          </p>
        </div>
      )}

      {!loading && !error && body && (
        <>
          {historyAvailable && (
            <p className="mt-4 text-xs text-grey-mid">
              Station history stored {formatDate(body.history_fetched_at, { withTime: true })} · {body.method}
            </p>
          )}
          <div className="mt-6 grid gap-6 lg:grid-cols-2">
            {cases.map((c) => (
              <BacktestCaseCard key={c.case_id} summary={c} />
            ))}
          </div>
          {Array.isArray(body.not_backtested) && body.not_backtested.length > 0 && (
            <section className="mt-8">
              <h2 className="text-sm font-semibold text-white">Case studies not backtested</h2>
              <ul className="mt-2 space-y-1 text-xs text-grey-mid">
                {body.not_backtested.map((n) => (
                  <li key={n.case_id}>
                    <span className="font-mono text-grey-light">{n.case_id}</span>: {n.reason}
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </div>
  );
}
