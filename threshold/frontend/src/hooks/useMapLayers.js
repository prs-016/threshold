import { useEffect, useState } from "react";

import { api } from "../utils/api";
import { normalizeLayers } from "../utils/mapLayers";

/**
 * GET /api/v1/map/layers once. status: "loading" | "ok" | "error".
 * On error the layers stay empty and the panel says "No data".
 */
export default function useMapLayers() {
  const [state, setState] = useState({ status: "loading", layers: [], skipped: [], history: null, generatedAt: null });

  useEffect(() => {
    let active = true;
    api.getMapLayers()
      .then((payload) => {
        if (!active) return;
        setState({
          status: "ok",
          layers: normalizeLayers(payload),
          skipped: Array.isArray(payload?.skipped) ? payload.skipped : [],
          history: payload?.history?.available ? payload.history : null,
          generatedAt: payload?.generated_at ?? null,
        });
      })
      .catch(() => {
        if (active) setState({ status: "error", layers: [], skipped: [], history: null, generatedAt: null });
      });
    return () => { active = false; };
  }, []);

  return state;
}
