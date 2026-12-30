import { useCallback, useEffect, useState } from "react";

import { api } from "../utils/api";

/**
 * Loads /api/v1/triggers/rounds/{roundId}: the round's payout triggers, their
 * latest readings and the history of checks.
 * status: "loading" | "ready" | "error" | "none" (no such round on this API).
 */
export default function useRoundTriggers(roundId) {
  const [state, setState] = useState({ data: null, status: "loading" });
  const [attempt, setAttempt] = useState(0);
  const reload = useCallback(() => setAttempt((n) => n + 1), []);

  useEffect(() => {
    if (!roundId) return undefined;
    let active = true;
    setState({ data: null, status: "loading" });
    api.getRoundTriggers(roundId).then(
      (data) => active && setState({ data, status: "ready" }),
      (error) => active && setState({ data: null, status: error?.status === 404 ? "none" : "error" })
    );
    return () => {
      active = false;
    };
  }, [roundId, attempt]);

  return { ...state, reload };
}
