import { useEffect, useState } from "react";
import { WifiOff } from "lucide-react";

import { getOfflineSnapshot, subscribeOffline } from "../../pwa/offlineState";

function readOnline() {
  return typeof navigator === "undefined" || navigator.onLine !== false;
}

/** "30 Dec 2026, 14:05" in the reader's locale and time zone; null for a bad value. */
export function formatSavedAt(iso, locale) {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return d.toLocaleString(locale, { dateStyle: "medium", timeStyle: "short" });
}

/** Banner text for the current state, or null when nothing needs saying. */
export function offlineMessage({ online, fromCache, cachedAt }, locale) {
  const when = formatSavedAt(cachedAt, locale);
  if (!online) {
    if (fromCache && when) return `Offline: showing data from ${when}.`;
    if (fromCache) return "Offline: showing saved data.";
    return "Offline: pages you opened before will load from saved data. New data needs a connection.";
  }
  if (fromCache) {
    return when
      ? `Live data unavailable: showing data from ${when}.`
      : "Live data unavailable: showing saved data.";
  }
  return null;
}

export default function OfflineBanner() {
  const [online, setOnline] = useState(readOnline);
  const [snapshot, setSnapshot] = useState(getOfflineSnapshot);

  useEffect(() => {
    const update = () => setOnline(readOnline());
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    const unsubscribe = subscribeOffline(setSnapshot);
    setSnapshot(getOfflineSnapshot());
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
      unsubscribe();
    };
  }, []);

  const message = offlineMessage({ online, ...snapshot });
  return (
    <div role="status" aria-live="polite" data-testid="offline-banner-region">
      {message && (
        <div
          data-testid="offline-banner"
          className="flex items-center justify-center gap-2 border-b border-orange/40 bg-orange/15 px-4 py-1.5 text-xs font-medium text-orange"
        >
          <WifiOff className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>{message}</span>
        </div>
      )}
    </div>
  );
}
