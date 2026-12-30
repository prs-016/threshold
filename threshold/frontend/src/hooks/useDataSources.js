import { useApiResource } from "./useApiResource";

/**
 * GET /api/v1/admin/data-sources:
 * { sources: [{source, name, provider, metrics, url, rows, status, last_attempt,
 *   last_success, last_error}], data_mode, last_data_refresh, ingest_running }
 */
export default function useDataSources() {
  const state = useApiResource({
    endpoint: "/api/v1/admin/data-sources",
    transform: (body) => ({
      ...body,
      sources: Array.isArray(body?.sources) ? body.sources : [],
    }),
  });
  return {
    ...state,
    sources: state.data?.sources ?? [],
    dataMode: state.data?.data_mode ?? null,
    lastRefresh: state.data?.last_data_refresh ?? null,
    ingestRunning: Boolean(state.data?.ingest_running),
  };
}
