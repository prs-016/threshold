import { useMemo } from "react";
import { useApiResource, buildQuery } from "./useApiResource";
import { numOrNull } from "../utils/format";

export function normalizeTriageRegion(region) {
  const score = numOrNull(region.threshold_proximity_score ?? region.current_score);
  return {
    ...region,
    id: region.id ?? region.region_id,
    name: region.name,
    current_score: score,
    threshold_proximity_score: score,
    threat_type: region.threat_type ?? region.primary_threat ?? null,
  };
}

/**
 * The API already sorts NULLs last; keep that order stable on the client too
 * so a region with no data never sits above a scored one.
 */
export function sortNullScoresLast(rows) {
  return rows
    .map((row, index) => ({ row, index }))
    .sort((a, b) => (a.row.current_score == null) - (b.row.current_score == null) || a.index - b.index)
    .map(({ row }) => row);
}

export default function useTriageQueue(filters = {}) {
  // Serialize filters to a string so `useMemo` dep comparison is by value,
  // not by object reference — prevents infinite refetch on default `filters = {}`
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const query = useMemo(() => buildQuery(filters), [JSON.stringify(filters)]);
  const state = useApiResource({
    endpoint: `/api/v1/triage${query}`,
    // No extra `dependencies` — endpoint already encodes the query string.
    transform: (rows) => sortNullScoresLast(rows.map(normalizeTriageRegion)),
  });
  return { ...state, queue: state.data ?? [] };
}
