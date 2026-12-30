import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";

import { handleWorkerMessage } from "../../pwa/offlineState";
import { applyUpdate, registerServiceWorker } from "../../pwa/register";

/**
 * Registers the service worker (production, https/localhost only) and shows
 * "Update available" when a new build is waiting. The new worker only takes
 * over when the reader presses Reload, so a page never changes under them.
 */
export default function UpdateToast({ register = registerServiceWorker, apply = applyUpdate }) {
  const [waiting, setWaiting] = useState(null);

  useEffect(() => {
    let active = true;
    const start = () =>
      register({
        onUpdate: (worker) => active && setWaiting(worker),
        onMessage: handleWorkerMessage,
      });
    if (typeof document === "undefined" || document.readyState === "complete") {
      start();
      return () => {
        active = false;
      };
    }
    window.addEventListener("load", start, { once: true });
    return () => {
      active = false;
      window.removeEventListener("load", start);
    };
  }, [register]);

  if (!waiting) return null;
  return (
    <div
      role="status"
      aria-live="polite"
      data-testid="update-toast"
      className="fixed bottom-4 right-4 z-[60] flex items-center gap-3 rounded-xl border border-teal-light/40 bg-navy/95 px-4 py-3 text-sm text-white shadow-lg backdrop-blur-md"
    >
      <span>Update available</span>
      <button
        type="button"
        onClick={() => apply(waiting)}
        className="flex items-center gap-1.5 rounded-lg bg-teal-light px-3 py-1 text-xs font-bold text-navy hover:brightness-110"
      >
        <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
        Reload
      </button>
      <button
        type="button"
        onClick={() => setWaiting(null)}
        aria-label="Dismiss update notice"
        className="rounded px-1 text-grey-mid hover:text-white"
      >
        <span aria-hidden="true">×</span>
      </button>
    </div>
  );
}
