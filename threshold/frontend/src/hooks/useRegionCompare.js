import { useEffect, useRef, useState } from "react";
import { request } from "../utils/api";
import { normalizeRegion } from "./useRegions";

const PENDING = { region: null, signals: [], error: null, signalsError: null, loading: true };

/**
 * Region detail + stress signals for each selected id, fetched in parallel.
 * Returns { [id]: { region, signals, error, signalsError, loading } }. A failed
 * request leaves that region's values null; nothing is filled in. Regions that
 * stay selected are not fetched again when the selection changes.
 */
export default function useRegionCompare(ids) {
  const key = (ids ?? []).join(",");
  const cache = useRef({});
  const mounted = useRef(true);
  const [, setVersion] = useState(0);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    const list = key ? key.split(",") : [];
    list
      .filter((id) => !cache.current[id])
      .forEach((id) => {
        cache.current[id] = PENDING;
        const enc = encodeURIComponent(id);
        Promise.allSettled([request(`/api/v1/regions/${enc}`), request(`/api/v1/regions/${enc}/stress-signals`)]).then(
          ([detail, signals]) => {
            cache.current[id] = {
              region: detail.status === "fulfilled" ? normalizeRegion(detail.value) : null,
              signals: signals.status === "fulfilled" && Array.isArray(signals.value) ? signals.value : [],
              error: detail.status === "rejected" ? detail.reason : null,
              signalsError: signals.status === "rejected" ? signals.reason : null,
              loading: false,
            };
            if (mounted.current) setVersion((v) => v + 1);
          }
        );
      });
  }, [key]);

  const out = {};
  (key ? key.split(",") : []).forEach((id) => {
    out[id] = cache.current[id] ?? PENDING;
  });
  return out;
}
