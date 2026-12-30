import { useCallback, useEffect, useState } from "react";

import { api } from "../utils/api";
import { poolsQuery } from "../utils/matching";

/**
 * Loads GET /api/v1/matching/pools (optionally for one round or region).
 * status: "loading" | "ready" | "error". On error pools stays [] so pages
 * that only show pools in passing simply show none.
 */
export default function useMatchingPools({ roundId, regionId, enabled = true } = {}) {
  const [state, setState] = useState({ pools: [], status: enabled ? "loading" : "ready", error: null });
  const [attempt, setAttempt] = useState(0);
  const reload = useCallback(() => setAttempt((n) => n + 1), []);

  useEffect(() => {
    if (!enabled) return undefined;
    let active = true;
    setState((prev) => ({ ...prev, status: "loading" }));
    api.getMatchingPools(poolsQuery({ roundId, regionId })).then(
      (pools) => {
        if (active) setState({ pools: Array.isArray(pools) ? pools : [], status: "ready", error: null });
      },
      (error) => {
        if (active) setState({ pools: [], status: "error", error });
      }
    );
    return () => {
      active = false;
    };
  }, [roundId, regionId, enabled, attempt]);

  return { ...state, reload };
}
