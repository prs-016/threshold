import { useEffect, useState } from "react";
import { Info, X } from "lucide-react";
import { Link } from "react-router-dom";

import { HAS_STRIPE } from "../../config";
import { api } from "../../utils/api";

export const DEMO_BANNER_KEY = "threshold.demoBanner.dismissed";

function readDismissed() {
  try {
    return window.localStorage.getItem(DEMO_BANNER_KEY) === "1";
  } catch {
    return false;
  }
}

/** The Solana ledger is in demo when it only writes local records (no devnet signer). */
export function isSolanaDemo(transparency) {
  if (!transparency) return false;
  if (transparency.ledger_mode) {
    return !["program", "memo"].includes(String(transparency.ledger_mode).toLowerCase());
  }
  return !transparency.signer;
}

/** Data freshness from /health data_mode: live | stale | empty. Live needs no notice. */
export function dataNotice(health) {
  const mode = String(health?.data_mode ?? "").toLowerCase();
  if (mode === "empty") return "Data not loaded yet";
  if (mode === "stale") return "Data is more than 2 days old";
  return null;
}

/**
 * Which payment rails run in demo (no money moves). Returns null when the
 * backend's /health did not answer, so an unreachable API shows no banner.
 */
export function demoReasons({ health, transparency, hasStripe = HAS_STRIPE }) {
  if (!health) return null;
  const reasons = [];
  if (!hasStripe) reasons.push("Stripe in demo");
  if (isSolanaDemo(transparency)) reasons.push("Solana ledger in demo");
  return reasons;
}

export default function DemoBanner() {
  const [dismissed, setDismissed] = useState(readDismissed);
  const [state, setState] = useState(null);

  useEffect(() => {
    if (dismissed) return undefined;
    let active = true;
    Promise.allSettled([api.getHealth(), api.getTransparency()]).then(([health, transparency]) => {
      if (!active) return;
      const h = health.status === "fulfilled" ? health.value : null;
      setState({
        notice: h ? dataNotice(h) : null,
        reasons: demoReasons({ health: h, transparency: transparency.status === "fulfilled" ? transparency.value : null }),
      });
    });
    return () => {
      active = false;
    };
  }, [dismissed]);

  const reasons = state?.reasons ?? [];
  if (dismissed || !state || (!state.notice && reasons.length === 0)) return null;

  const dismiss = () => {
    try {
      window.localStorage.setItem(DEMO_BANNER_KEY, "1");
    } catch {
      // storage unavailable: hide for this visit only
    }
    setDismissed(true);
  };

  return (
    <div
      role="region"
      aria-label="Data and demo notice"
      data-testid="demo-banner"
      className="flex items-start justify-center gap-3 border-b border-yellow/30 bg-yellow/10 px-4 py-1.5 text-xs text-yellow"
    >
      <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <div className="flex flex-col items-center gap-0.5 text-center">
        {state.notice && (
          <span data-testid="data-notice" className="font-medium">
            {state.notice}.{" "}
            <Link to="/sources" className="underline decoration-yellow/50 hover:text-white">
              See data sources
            </Link>
          </span>
        )}
        {reasons.length > 0 && (
          <span data-testid="payments-notice" className="text-[11px] text-yellow/75">
            Payments are in demo mode: no money moves ({reasons.join(", ")}).
          </span>
        )}
      </div>
      <button
        type="button"
        onClick={dismiss}
        aria-label="Dismiss notice"
        className="rounded p-0.5 text-yellow/80 hover:bg-yellow/20 hover:text-yellow"
      >
        <X className="h-3.5 w-3.5" aria-hidden="true" />
      </button>
    </div>
  );
}
