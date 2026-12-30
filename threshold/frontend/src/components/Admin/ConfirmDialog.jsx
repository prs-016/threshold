import { useEffect, useRef } from "react";

/**
 * In-page confirmation for an admin write. Names the action and its target;
 * Cancel has focus by default and Escape cancels.
 */
export default function ConfirmDialog({ open, action, target, detail, busy = false, onConfirm, onCancel }) {
  const cancelRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    cancelRef.current?.focus();
    const onKey = (e) => {
      if (e.key === "Escape" && !busy) onCancel?.();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, busy, onCancel]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="admin-confirm-title"
        aria-describedby="admin-confirm-target"
        className="w-full max-w-md rounded-xl border border-amber-500/40 bg-navy p-6 shadow-2xl"
      >
        <h2 id="admin-confirm-title" className="text-lg font-semibold text-white">
          Confirm: {action}
        </h2>
        <p id="admin-confirm-target" className="mt-3 text-sm text-grey-mid">
          Target: <span className="font-mono text-white">{target}</span>
        </p>
        {detail ? <p className="mt-2 text-sm text-grey-mid">{detail}</p> : null}
        <p className="mt-3 text-xs text-amber-300">This changes shared data on the server and may write to Solana devnet.</p>
        <div className="mt-6 flex justify-end gap-3">
          <button
            ref={cancelRef}
            type="button"
            onClick={onCancel}
            disabled={busy}
            className="rounded-md border border-grey-dark px-4 py-2 text-sm text-grey-mid hover:text-white disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={busy}
            className="rounded-md bg-amber-500 px-4 py-2 text-sm font-semibold text-navy hover:bg-amber-400 disabled:opacity-50"
          >
            {busy ? "Working…" : "Confirm"}
          </button>
        </div>
      </div>
    </div>
  );
}
