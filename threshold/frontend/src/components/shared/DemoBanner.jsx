import { useEffect, useState } from "react";
import { Info, X } from "lucide-react";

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

/**
 * Work out which parts of the app run on demo data. Returns null when the
 * backend's /health did not answer, so an unreachable API shows no banner.
 */
export function demoReasons({ health, transparency, hasStripe = HAS_STRIPE }) {
  if (!health) return null;
  const reasons = [];
  if (/demo|seed/i.test(String(health.data_mode ?? ""))) reasons.push("seed data");
  if (!hasStripe) reasons.push("Stripe in demo");
  if (isSolanaDemo(transparency)) reasons.push("Solana ledger in demo");
  return reasons;
}

export default function DemoBanner() {
  const [dismissed, setDismissed] = useState(readDismissed);
  const [reasons, setReasons] = useState(null);

  useEffect(() => {
    if (dismissed) return undefined;
    let active = true;
    Promise.allSettled([api.getHealth(), api.getTransparency()]).then(([health, transparency]) => {
      if (!active) return;
      setReasons(
        demoReasons({
          health: health.status === "fulfilled" ? health.value : null,
          transparency: transparency.status === "fulfilled" ? transparency.value : null,
        })
      );
    });
    return () => {
      active = false;
    };
  }, [dismissed]);

  if (dismissed || !reasons || reasons.length === 0) return null;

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
      aria-label="Demo mode notice"
      data-testid="demo-banner"
      className="flex items-center justify-center gap-3 border-b border-yellow/30 bg-yellow/10 px-4 py-1.5 text-xs text-yellow"
    >
      <Info className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>
        Demo mode: data is illustrative and no money moves.
        <span className="ml-1 text-yellow/70">({reasons.join(", ")})</span>
      </span>
      <button
        type="button"
        onClick={dismiss}
        aria-label="Dismiss demo notice"
        className="rounded p-0.5 text-yellow/80 hover:bg-yellow/20 hover:text-yellow"
      >
        <X className="h-3.5 w-3.5" aria-hidden="true" />
      </button>
    </div>
  );
}
