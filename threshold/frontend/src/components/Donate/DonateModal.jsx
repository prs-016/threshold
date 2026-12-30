import React, { useEffect, useState } from "react";
import { Elements, CardElement, useElements, useStripe } from "@stripe/react-stripe-js";
import { ExternalLink, Globe, Info, ShieldCheck, X } from "lucide-react";

import { HAS_STRIPE, STRIPE_PUBLISHABLE_KEY, isSolanaSignature, solanaExplorerTxUrl } from "../../config";
import { api } from "../../utils/api";
import { ReceiptLink } from "./ReceiptLink";
import SolanaPayPanel from "./SolanaPayPanel";
import MatchQuote from "../Matching/MatchQuote";

const PRESETS = ["25", "50", "100", "500"];

// Stripe.js is only fetched when a real publishable key is configured, and
// only the first time the modal opens, so demo mode never calls js.stripe.com.
let stripePromise = null;
function getStripe() {
  if (!HAS_STRIPE) return null;
  if (!stripePromise) {
    stripePromise = import("@stripe/stripe-js").then(({ loadStripe }) => loadStripe(STRIPE_PUBLISHABLE_KEY));
  }
  return stripePromise;
}

const MODAL_CSS = `
@keyframes modalFadeIn { from { opacity: 0; } to { opacity: 1; } }
@keyframes modalSlideUp {
  from { opacity: 0; transform: translateY(16px) scale(0.98); }
  to   { opacity: 1; transform: translateY(0) scale(1); }
}
`;

function useModalCss() {
  useEffect(() => {
    if (document.getElementById("modal-css")) return;
    const s = document.createElement("style");
    s.id = "modal-css";
    s.textContent = MODAL_CSS;
    document.head.appendChild(s);
  }, []);
}

/** Pull the fields we care about out of the contribute response, whatever version of the API sent it. */
export function readContribution(data = {}) {
  const clientSecret = data.client_secret ?? data.stripe_client_secret ?? null;
  const txHash = data.solana_tx_hash ?? data.blockchain_hash ?? data.tx_hash ?? data.solana_tx ?? null;
  // The backend sets on_chain=false for mock or locally recorded hashes.
  const chainStatus = data.on_chain === false ? "mock" : (data.solana_status ?? data.blockchain_status ?? null);
  const isDemo = data.status === "demo_pledge" || (!clientSecret && !data.stripe_payment_intent);
  const contributionId = typeof data.contribution_id === "string" ? data.contribution_id : null;
  return { clientSecret, txHash, chainStatus, isDemo, status: data.status ?? null, contributionId };
}

function chainLooksReal(txHash, chainStatus) {
  if (!isSolanaSignature(txHash)) return false;
  return !/mock|local|simulat|demo|fail|error/i.test(String(chainStatus ?? ""));
}

function ResultPanel({ result, onClose }) {
  const { kind, txHash, chainStatus, amount, note, receiptId } = result;
  const onChain = chainLooksReal(txHash, chainStatus);
  const heading = kind === "paid" ? "Test payment confirmed" : "Demo pledge recorded";

  return (
    <div className="py-4 text-center" data-testid="donate-result">
      <div className="mx-auto mb-5 flex h-16 w-16 items-center justify-center rounded-full border border-teal-light/30 bg-teal/20">
        <ShieldCheck className="h-9 w-9 text-teal-light" />
      </div>
      <h3 className="mb-2 text-2xl font-bold text-white">{heading}</h3>
      <p className="mb-6 px-4 text-sm leading-relaxed text-grey-mid">
        {kind === "paid"
          ? `Stripe confirmed your $${amount} test-mode payment. No real money moves in test mode.`
          : `Your $${amount} pledge was recorded. No money moved and no card was charged.`}
      </p>
      {note && <p className="mb-4 px-4 text-xs leading-relaxed text-grey-mid">{note}</p>}

      <div className="mb-4 rounded-2xl border border-teal-light/20 bg-black/40 p-4 text-left">
        {txHash ? (
          onChain ? (
            <>
              <div className="mb-2 font-mono text-[10px] uppercase tracking-widest text-teal-light">
                Solana devnet record
              </div>
              <div className="mb-3 break-all font-mono text-[10px] text-white/60">{txHash}</div>
              <a
                href={solanaExplorerTxUrl(txHash)}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-2 rounded-xl border border-teal-light/30 px-3 py-2 text-xs font-semibold text-teal-light transition-colors hover:text-white"
              >
                <Globe className="h-3.5 w-3.5" />
                View on Solana Explorer (devnet)
                <ExternalLink className="h-3 w-3" />
              </a>
            </>
          ) : (
            <>
              <div className="mb-2 font-mono text-[10px] uppercase tracking-widest text-grey-mid">Ledger ID</div>
              <div className="mb-2 break-all font-mono text-[10px] text-white/60">{txHash}</div>
              <p className="text-[10px] leading-relaxed text-grey-mid">
                Recorded in the local ledger only{chainStatus ? ` (${chainStatus})` : ""}. It is not on-chain, so there
                is no explorer link.
              </p>
            </>
          )
        ) : (
          <p className="text-[10px] leading-relaxed text-grey-mid">No ledger record was returned for this pledge.</p>
        )}
      </div>

      <ReceiptLink receiptId={receiptId} />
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

function EmailField({ email, setEmail }) {
  return (
    <div>
      <label htmlFor="donor-email" className="mb-2 block font-mono text-[10px] uppercase tracking-widest text-grey-mid">
        Email (optional, for a receipt)
      </label>
      <input
        id="donor-email"
        type="email"
        placeholder="you@example.com"
        className="w-full rounded-2xl border border-grey-dark/50 bg-black/40 px-4 py-3 text-sm text-white placeholder-grey-mid/70 transition-all focus:border-teal-light/50 focus:outline-none"
        value={email}
        onChange={(e) => setEmail(e.target.value)}
      />
    </div>
  );
}

function ErrorBox({ message }) {
  if (!message) return null;
  return (
    <div role="alert" className="rounded-xl border border-red-alert/30 bg-red-alert/10 p-3 text-xs text-red-300">
      {message}
    </div>
  );
}

async function postContribution(roundId, amount, email) {
  const payload = { amount_usd: Number.parseFloat(amount) };
  if (email.trim()) payload.donor_email = email.trim();
  return api.contribute(roundId, payload);
}

/** No publishable key: no card field, just a labelled demo pledge. */
function DemoPledgeForm({ roundId, amount, onDone }) {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function handleSubmit(e) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const data = await postContribution(roundId, amount, email);
      const info = readContribution(data);
      onDone({
        kind: "demo",
        amount,
        txHash: info.txHash,
        chainStatus: info.chainStatus,
        // An unpaid PaymentIntent is never recorded, so it has no receipt.
        receiptId: info.clientSecret ? null : info.contributionId,
        note: info.clientSecret
          ? "The server opened a Stripe test PaymentIntent, but this build has no Stripe publishable key, so no card was collected or charged."
          : null,
      });
    } catch (err) {
      setError(err.message || "Pledge failed. Please retry.");
      setBusy(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-5" aria-label="Demo pledge">
      <div className="flex items-start gap-3 rounded-2xl border border-orange/30 bg-orange/10 p-4 text-xs leading-relaxed text-white">
        <Info size={16} className="mt-0.5 shrink-0 text-orange" />
        <p>
          <span className="font-bold text-orange">Demo pledge (no money moves).</span> Card payments are off in this
          build. Your pledge is added to the round total and written to the transparency ledger.
        </p>
      </div>
      <EmailField email={email} setEmail={setEmail} />
      <ErrorBox message={error} />
      <button
        type="submit"
        disabled={busy}
        className="flex w-full items-center justify-center gap-2 rounded-2xl bg-white py-4 text-sm font-bold uppercase tracking-widest text-black transition-all hover:bg-teal-light disabled:cursor-not-allowed disabled:opacity-50"
      >
        {busy ? "Recording…" : `Record $${amount} demo pledge`}
      </button>
    </form>
  );
}

/** Publishable key present: collect a card and confirm the PaymentIntent the backend created. */
function CardPaymentForm({ roundId, amount, onDone }) {
  const stripe = useStripe();
  const elements = useElements();
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function handleSubmit(e) {
    e.preventDefault();
    if (!stripe || !elements) return;
    setBusy(true);
    setError(null);
    try {
      const data = await postContribution(roundId, amount, email);
      const info = readContribution(data);
      if (!info.clientSecret) {
        // Backend has no secret key: it recorded a demo pledge instead.
        onDone({
          kind: "demo",
          amount,
          txHash: info.txHash,
          chainStatus: info.chainStatus,
          receiptId: info.contributionId,
          note: "The server is in demo mode, so your card was not charged.",
        });
        return;
      }
      const card = elements.getElement(CardElement);
      const { error: stripeError, paymentIntent } = await stripe.confirmCardPayment(info.clientSecret, {
        payment_method: { card, billing_details: email.trim() ? { email: email.trim() } : undefined },
      });
      if (stripeError) {
        throw new Error(stripeError.message || "Card payment failed.");
      }
      onDone({
        kind: paymentIntent?.status === "succeeded" ? "paid" : "demo",
        amount,
        txHash: info.txHash,
        chainStatus: info.chainStatus,
        // Recorded once Stripe's webhook confirms the payment; the receipt page says so until then.
        receiptId: paymentIntent?.status === "succeeded" ? info.contributionId : null,
        note: paymentIntent?.status === "succeeded" ? null : `Stripe status: ${paymentIntent?.status ?? "unknown"}.`,
      });
    } catch (err) {
      setError(err.message || "Payment failed. Please retry.");
      setBusy(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-5" aria-label="Card payment">
      <EmailField email={email} setEmail={setEmail} />
      <div>
        <div className="mb-2 block font-mono text-[10px] uppercase tracking-widest text-grey-mid">Card (Stripe test mode)</div>
        <div className="min-h-[52px] rounded-2xl border border-grey-dark/50 bg-black/40 p-4 transition-all focus-within:border-teal-light/50">
          <CardElement
            options={{
              style: {
                base: { fontSize: "15px", color: "#ffffff", "::placeholder": { color: "#7f8c8d" }, fontFamily: "monospace" },
                invalid: { color: "#ff4d4d" },
              },
            }}
          />
        </div>
      </div>
      <ErrorBox message={error} />
      <div className="flex items-start gap-3 rounded-2xl border border-teal-light/20 bg-teal/10 p-4 text-xs leading-relaxed text-teal-light/80">
        <ShieldCheck size={16} className="mt-0.5 shrink-0" />
        <p>
          Card details go straight to Stripe. Each contribution is also written to the public ledger, so anyone can
          check it.
        </p>
      </div>
      <button
        type="submit"
        disabled={!stripe || busy}
        className="flex w-full items-center justify-center gap-2 rounded-2xl bg-white py-4 text-sm font-bold uppercase tracking-widest text-black transition-all hover:bg-teal-light disabled:cursor-not-allowed disabled:opacity-50"
      >
        {busy ? "Processing…" : `Pay $${amount} (test mode)`}
      </button>
    </form>
  );
}

/**
 * The one donate modal used by both the Fund page and region briefs.
 * Props: open, onClose, roundId, regionName, matchingPools (pools that apply to this round, optional).
 */
export default function DonateModal({ open, onClose, roundId, regionName, matchingPools = [] }) {
  const [amount, setAmount] = useState("50");
  const [result, setResult] = useState(null);
  const [method, setMethod] = useState("usd"); // "usd" (card or demo pledge) | "solana"
  useModalCss();

  useEffect(() => {
    if (!open) {
      setResult(null);
      setMethod("usd");
    }
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => e.key === "Escape" && onClose?.();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open || !roundId) return null;

  const stripe = getStripe();

  return (
    <div
      className="fixed inset-0 z-[200] flex items-center justify-center p-4"
      style={{ animation: "modalFadeIn 0.2s ease" }}
      role="dialog"
      aria-modal="true"
      aria-labelledby="donate-title"
    >
      <div className="absolute inset-0 bg-black/80 backdrop-blur-md" onClick={onClose} />
      <div
        className="relative max-h-[95vh] w-full max-w-lg overflow-y-auto rounded-[32px] border border-white/10 bg-[#080f1a] shadow-2xl"
        style={{ animation: "modalSlideUp 0.22s cubic-bezier(0.16,1,0.3,1)" }}
      >
        <div className="h-1 bg-gradient-to-r from-teal-light via-orange to-red-alert" />
        <div className="p-8">
          <div className="mb-8 flex items-start justify-between">
            <div>
              <div className="mb-1 flex items-center gap-2">
                <Globe className="h-4 w-4 text-teal-light" />
                <span className="font-mono text-[10px] uppercase tracking-[0.3em] text-teal-light">Funding round</span>
              </div>
              <h2 id="donate-title" className="text-2xl font-bold text-white">
                Support {regionName || "this region"}
              </h2>
            </div>
            <button type="button" aria-label="Close" onClick={onClose} className="rounded-full p-2 transition-colors hover:bg-white/5">
              <X className="h-5 w-5 text-grey-mid" />
            </button>
          </div>

          {result ? (
            <ResultPanel result={result} onClose={onClose} />
          ) : (
            <>
              <div className="mb-7">
                <div className="mb-3 font-mono text-[10px] uppercase tracking-widest text-grey-mid">Amount (USD)</div>
                <div className="grid grid-cols-4 gap-3">
                  {PRESETS.map((val) => (
                    <button
                      type="button"
                      key={val}
                      onClick={() => setAmount(val)}
                      aria-pressed={amount === val}
                      className={`rounded-xl border py-3 font-mono text-sm transition-all ${
                        amount === val
                          ? "border-white bg-white text-black shadow-[0_0_20px_rgba(255,255,255,0.15)]"
                          : "border-white/10 bg-white/5 text-white hover:border-white/30"
                      }`}
                    >
                      ${val}
                    </button>
                  ))}
                </div>
              </div>

              <MatchQuote pools={matchingPools} amount={amount} method={method} />

              <div className="mb-6 grid grid-cols-2 gap-3" aria-label="Payment method">
                {[
                  ["usd", stripe ? "Card (test mode)" : "Pledge in USD"],
                  ["solana", "Pay with Solana (devnet USDC)"],
                ].map(([key, label]) => (
                  <button
                    type="button"
                    key={key}
                    onClick={() => setMethod(key)}
                    aria-pressed={method === key}
                    className={`rounded-xl border px-3 py-3 text-xs font-semibold transition-all ${
                      method === key
                        ? "border-teal-light bg-teal-light/15 text-white"
                        : "border-white/10 bg-white/5 text-grey-mid hover:border-white/30"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>

              {method === "solana" ? (
                <SolanaPayPanel roundId={roundId} amount={amount} onClose={onClose} />
              ) : stripe ? (
                <Elements stripe={stripe}>
                  <CardPaymentForm roundId={roundId} amount={amount} onDone={setResult} />
                </Elements>
              ) : (
                <DemoPledgeForm roundId={roundId} amount={amount} onDone={setResult} />
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
