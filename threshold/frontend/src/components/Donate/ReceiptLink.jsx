import React from "react";
import { ShieldCheck } from "lucide-react";

import { receiptPath } from "../../utils/receipt";

/** "View receipt" link for a recorded contribution (plain link: works with or without a router). */
export function ReceiptLink({ receiptId }) {
  const href = receiptPath(receiptId);
  if (!href) return null;
  return (
    <a
      href={href}
      data-testid="view-receipt"
      className="mb-3 flex w-full items-center justify-center gap-2 rounded-2xl border border-teal-light/40 py-3 text-sm font-semibold text-teal-light transition-colors hover:text-white"
    >
      <ShieldCheck className="h-4 w-4" />
      View receipt
    </a>
  );
}
