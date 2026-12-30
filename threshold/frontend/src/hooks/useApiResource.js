import { useEffect, useMemo, useRef, useState } from "react";
import { request } from "../utils/api";

export function useApiResource({
  endpoint,
  fallbackData,
  initialData,
  transform,
  enabled = true,
  dependencies = [],
  requestOptions,
}) {
  const [data, setData] = useState(initialData ?? fallbackData);
  const [loading, setLoading] = useState(Boolean(enabled));
  const [error, setError] = useState(null);
  const [source, setSource] = useState("loading");

  // Keep the latest transform/fallback without re-running the effect when a
  // caller passes a fresh inline function or array on every render.
  const transformRef = useRef(transform);
  const fallbackRef = useRef(fallbackData);
  const initialRef = useRef(initialData);
  transformRef.current = transform;
  fallbackRef.current = fallbackData;
  initialRef.current = initialData;

  useEffect(() => {
    let active = true;
    const fallback = fallbackRef.current;

    // A new endpoint must never show the previous endpoint's data.
    setData(initialRef.current ?? fallback);

    async function load() {
      if (!enabled || !endpoint) {
        setLoading(false);
        setError(null);
        setSource("disabled");
        return;
      }

      setLoading(true);
      setError(null);

      try {
        const response = await request(endpoint, requestOptions);
        if (!active) {
          return;
        }

        const nextData = transformRef.current ? transformRef.current(response) : response;
        const isEmpty =
          nextData == null ||
          (Array.isArray(nextData) && nextData.length === 0) ||
          (typeof nextData === "object" && !Array.isArray(nextData) && Object.keys(nextData).length === 0);

        if (isEmpty && fallback != null) {
          setData(fallback);
          setSource("fallback");
          return;
        }

        setData(nextData);
        setSource("live");
      } catch (nextError) {
        if (!active) {
          return;
        }

        setError(nextError);
        setData(fallback);
        setSource("fallback");
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    }

    load();

    return () => {
      active = false;
    };
  }, [enabled, endpoint, ...dependencies]); // eslint-disable-line react-hooks/exhaustive-deps

  return useMemo(
    () => ({
      data,
      loading,
      error,
      source,
      isFallback: source === "fallback",
      isLive: source === "live",
    }),
    [data, error, loading, source]
  );
}

export function buildQuery(params = {}) {
  const search = new URLSearchParams();

  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  });

  const query = search.toString();
  return query ? `?${query}` : "";
}
