import { useCallback, useEffect, useState } from "react";

import { api } from "../utils/api";

/**
 * Loads /api/v1/impact/rounds (no id) or /api/v1/impact/rounds/{id}.
 * status: "loading" | "ready" | "error" | "not_found".
 */
export default function useImpact(roundId) {
  const [state, setState] = useState({ data: null, status: "loading", error: null });
  const [attempt, setAttempt] = useState(0);
  const reload = useCallback(() => setAttempt((n) => n + 1), []);

  useEffect(() => {
    let active = true;
    setState({ data: null, status: "loading", error: null });
    const load = roundId ? api.getImpactRound(roundId) : api.getImpactRounds();
    load.then(
      (data) => {
        if (active) setState({ data, status: "ready", error: null });
      },
      (error) => {
        if (active) setState({ data: null, status: error?.status === 404 && roundId ? "not_found" : "error", error });
      }
    );
    return () => {
      active = false;
    };
  }, [roundId, attempt]);

  return { ...state, reload };
}
