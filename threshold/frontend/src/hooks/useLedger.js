import { useCallback, useEffect, useState } from "react";

import { api } from "../utils/api";
import { normalizeLedgerRow, transactionToLedgerRow } from "../utils/ledger";

/**
 * Loads the transparency ledger. Falls back to /fund/transactions when the
 * backend has no /fund/ledger yet (404), so the page still works against it.
 */
export default function useLedger() {
  const [state, setState] = useState({ rows: [], status: "loading", source: null, error: null });
  const [attempt, setAttempt] = useState(0);

  const reload = useCallback(() => setAttempt((n) => n + 1), []);

  useEffect(() => {
    let active = true;
    setState((prev) => ({ ...prev, status: "loading", error: null }));

    async function load() {
      try {
        const rows = await api.getLedger();
        if (!active) return;
        const list = Array.isArray(rows) ? rows : rows?.records ?? [];
        setState({ rows: list.map(normalizeLedgerRow), status: "ready", source: "ledger", error: null });
      } catch (error) {
        if (!active) return;
        if (error?.status !== 404) {
          setState({ rows: [], status: "error", source: null, error });
          return;
        }
        try {
          const txs = await api.getTransactions();
          if (!active) return;
          setState({
            rows: (Array.isArray(txs) ? txs : []).map(transactionToLedgerRow),
            status: "ready",
            source: "transactions",
            error: null,
          });
        } catch (fallbackError) {
          if (active) setState({ rows: [], status: "error", source: null, error: fallbackError });
        }
      }
    }

    load();
    return () => {
      active = false;
    };
  }, [attempt]);

  return { ...state, reload };
}
