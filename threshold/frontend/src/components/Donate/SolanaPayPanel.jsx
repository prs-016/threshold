import React, { useEffect, useMemo, useRef, useState } from "react";
import { ExternalLink, Globe, Info, ShieldCheck, Wallet } from "lucide-react";

import { isSolanaSignature, solanaExplorerTxUrl } from "../../config";
import { api } from "../../utils/api";
import { isExplorerUrl } from "../../utils/ledger";
import { encodeQr, qrToSvgPath } from "../../utils/qr";
import { ReceiptLink } from "./ReceiptLink";

export const POLL_MS = 3000;
const QR_BORDER = 4;

/** Only hand a solana: transfer URL to the wallet link, never another scheme from the API. */
export function isSolanaPayUrl(value) {
  return typeof value === "string" && /^solana:[1-9A-HJ-NP-Za-km-z]{32,44}(\?|$)/.test(value);
}

function explorerLink(url, signature) {
  if (isExplorerUrl(url)) return url;
  return isSolanaSignature(signature) ? solanaExplorerTxUrl(signature) : null;
}

export function QrCode({ text, size = 232 }) {
  const qr = useMemo(() => {
    try {
      return encodeQr(text);
    } catch {
      return null;
    }
  }, [text]);
  if (!qr) return null;
  const dim = qr.size + QR_BORDER * 2;
  return (
    <svg
      role="img"
      aria-label="Solana Pay QR code"
      data-testid="solana-pay-qr"
      data-qr-version={qr.version}
      width={size}
      height={size}
      viewBox={`0 0 ${dim} ${dim}`}
      shapeRendering="crispEdges"
      className="mx-auto rounded-xl"
    >
      <rect width={dim} height={dim} fill="#ffffff" />
      <path d={qrToSvgPath(qr, QR_BORDER)} fill="#000000" />
    </svg>
  );
}

function DevnetNote() {
  return (
    <div className="flex items-start gap-3 rounded-2xl border border-orange/30 bg-orange/10 p-4 text-xs leading-relaxed text-white">
      <Info size={16} className="mt-0.5 shrink-0 text-orange" />
      <p>
        <span className="font-bold text-orange">Devnet test tokens only.</span> This sends devnet USDC on Solana devnet,
        which has no value. Switch your wallet to devnet first. Never send mainnet funds to this address.
      </p>
    </div>
  );
}

function ExplorerAnchor({ href, children }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-2 rounded-xl border border-teal-light/30 px-3 py-2 text-xs font-semibold text-teal-light transition-colors hover:text-white"
    >
      <Globe className="h-3.5 w-3.5" />
      {children}
      <ExternalLink className="h-3 w-3" />
    </a>
  );
}

/**
 * Solana Pay donation in devnet USDC: create a transfer request, show it as a
 * QR code and a wallet link, and poll the backend every 3 s until the transfer
 * is confirmed on chain or the request expires. Polling stops when the panel
 * unmounts (modal closed) or the amount changes.
 */
export default function SolanaPayPanel({ roundId, amount, onClose }) {
  const [phase, setPhase] = useState("idle"); // idle | creating | pending | paid | expired
  const [request, setRequest] = useState(null);
  const [status, setStatus] = useState(null);
  const [error, setError] = useState(null);
  const timer = useRef(null);

  const stopPolling = () => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
  };

  // A different amount or round means a different request.
  useEffect(() => {
    stopPolling();
    setPhase("idle");
    setRequest(null);
    setStatus(null);
    setError(null);
  }, [roundId, amount]);

  useEffect(() => stopPolling, []);

  useEffect(() => {
    if (phase !== "pending" || !request) return undefined;
    let cancelled = false;
    const tick = async () => {
      try {
        const next = await api.getSolanaPayStatus(request.reference);
        if (cancelled) return;
        setStatus(next);
        if (next.status === "paid" || next.status === "expired") {
          setPhase(next.status);
          return;
        }
      } catch (err) {
        if (cancelled) return;
        setStatus((prev) => ({ ...(prev || {}), check_error: err.message || "Status check failed" }));
      }
      timer.current = setTimeout(tick, POLL_MS);
    };
    timer.current = setTimeout(tick, POLL_MS);
    return () => {
      cancelled = true;
      stopPolling();
    };
  }, [phase, request]);

  async function start() {
    setPhase("creating");
    setError(null);
    setStatus(null);
    try {
      const created = await api.createSolanaPay(roundId, { amount_usd: Number.parseFloat(amount) });
      if (!isSolanaPayUrl(created?.url)) throw new Error("The server did not return a Solana Pay URL.");
      setRequest(created);
      setPhase("pending");
    } catch (err) {
      setError(err.message || "Could not create a Solana Pay request.");
      setPhase("idle");
    }
  }

  if (phase === "paid" && status) {
    const paymentLink = explorerLink(status.explorer_url, status.signature);
    const recordLink = isExplorerUrl(status.record_explorer_url) ? status.record_explorer_url : null;
    return (
      <div className="py-2 text-center" data-testid="solana-pay-paid">
        <div className="mx-auto mb-5 flex h-16 w-16 items-center justify-center rounded-full border border-teal-light/30 bg-teal/20">
          <ShieldCheck className="h-9 w-9 text-teal-light" />
        </div>
        <h3 className="mb-2 text-2xl font-bold text-white">Devnet payment confirmed</h3>
        <p className="mb-6 px-4 text-sm leading-relaxed text-grey-mid">
          {`${request?.amount ?? status.amount_usd} devnet USDC arrived and was added to this round. Devnet tokens have no value.`}
        </p>
        <div className="mb-4 space-y-3 rounded-2xl border border-teal-light/20 bg-black/40 p-4 text-left">
          <div className="font-mono text-[10px] uppercase tracking-widest text-teal-light">Your transfer (devnet)</div>
          <div className="break-all font-mono text-[10px] text-white/60" data-testid="solana-pay-signature">
            {status.signature}
          </div>
          {paymentLink && <ExplorerAnchor href={paymentLink}>View payment on Solana Explorer (devnet)</ExplorerAnchor>}
          {recordLink && (
            <div className="pt-1">
              <ExplorerAnchor href={recordLink}>View THRESHOLD record (devnet)</ExplorerAnchor>
            </div>
          )}
        </div>
        <ReceiptLink receiptId={status.contribution_id ?? request?.contribution_id} />
        <button
          type="button"
          onClick={onClose}
          className="w-full rounded-2xl bg-teal-light py-4 text-sm font-bold uppercase tracking-widest text-black transition-all hover:brightness-110"
        >
          Done
        </button>
      </div>
    );
  }

  if ((phase === "pending" || phase === "expired") && request) {
    const expired = phase === "expired";
    return (
      <div className="space-y-5" data-testid="solana-pay-request">
        <DevnetNote />
        {expired ? (
          <div role="alert" className="rounded-xl border border-red-alert/30 bg-red-alert/10 p-3 text-xs text-red-300">
            This request expired after 30 minutes with no confirmed payment. Do not pay it; start a new one.
          </div>
        ) : (
          <>
            <div className="rounded-2xl bg-white p-3">
              <QrCode text={request.url} />
            </div>
            <a
              href={request.url}
              className="flex w-full items-center justify-center gap-2 rounded-2xl bg-white py-4 text-sm font-bold uppercase tracking-widest text-black transition-all hover:bg-teal-light"
            >
              <Wallet className="h-4 w-4" />
              Open in wallet
            </a>
          </>
        )}
        <dl className="grid grid-cols-[auto,1fr] gap-x-4 gap-y-2 rounded-2xl border border-white/10 bg-black/40 p-4 text-xs">
          <dt className="font-mono uppercase tracking-widest text-grey-mid">Amount</dt>
          <dd className="font-mono text-white" data-testid="solana-pay-amount">{`${request.amount} USDC (devnet)`}</dd>
          <dt className="font-mono uppercase tracking-widest text-grey-mid">To</dt>
          <dd className="break-all font-mono text-white/70">{request.recipient}</dd>
          <dt className="font-mono uppercase tracking-widest text-grey-mid">Reference</dt>
          <dd className="break-all font-mono text-white/70">{request.reference}</dd>
        </dl>
        {!expired && (
          <p className="text-center text-xs text-grey-mid" aria-live="polite">
            Waiting for the transfer to confirm on devnet…
          </p>
        )}
        {status?.check_error && !expired && (
          <p className="text-center text-[11px] text-orange" data-testid="solana-pay-check-error">
            {status.check_error}
          </p>
        )}
        {expired && (
          <button
            type="button"
            onClick={start}
            className="w-full rounded-2xl bg-white py-4 text-sm font-bold uppercase tracking-widest text-black transition-all hover:bg-teal-light"
          >
            Start a new request
          </button>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-5" data-testid="solana-pay-start">
      <DevnetNote />
      <p className="text-xs leading-relaxed text-grey-mid">
        Pay from any Solana Pay wallet (Phantom, Solflare). Your wallet signs the transfer itself; THRESHOLD confirms it
        on chain and adds it to the round and the public ledger.
      </p>
      {error && (
        <div role="alert" className="rounded-xl border border-red-alert/30 bg-red-alert/10 p-3 text-xs text-red-300">
          {error}
        </div>
      )}
      <button
        type="button"
        onClick={start}
        disabled={phase === "creating"}
        className="flex w-full items-center justify-center gap-2 rounded-2xl bg-white py-4 text-sm font-bold uppercase tracking-widest text-black transition-all hover:bg-teal-light disabled:cursor-not-allowed disabled:opacity-50"
      >
        {phase === "creating" ? "Creating request…" : `Create ${amount} devnet USDC request`}
      </button>
    </div>
  );
}
