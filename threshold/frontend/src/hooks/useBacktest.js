import { useApiResource } from "./useApiResource";

/**
 * GET /api/v1/backtest/cases:
 * { history_available, history_fetched_at, history_rows, window_days, watch_score,
 *   critical_score, method, message, cases: [...], not_backtested: [{case_id, reason}] }
 */
export default function useBacktest() {
  const state = useApiResource({ endpoint: "/api/v1/backtest/cases" });
  const body = state.data ?? null;
  return {
    ...state,
    body,
    cases: Array.isArray(body?.cases) ? body.cases : [],
    historyAvailable: Boolean(body?.history_available),
  };
}
