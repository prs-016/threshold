import { useCallback, useEffect, useRef, useState } from "react";
import { CheckCircle2, CircleSlash, ExternalLink, HelpCircle, Link2, RefreshCw } from "lucide-react";
import { Link, useParams } from "react-router-dom";

import { api } from "../utils/api";
import { formatDate, titleCase } from "../utils/format";
import { isExplorerUrl, recordTypeLabel } from "../utils/ledger";
import {
  buildBadgeSnippet,
  isReceiptId,
  placeName,
  receiptBadgeUrl,
  receiptMoney,
  receiptPageUrl,
  shareLinks,
  verificationState,
} from "../utils/receipt";

async function copyText(text, textarea) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // fall through to the selection fallback
  }
  try {
    textarea?.select();
    return document.execCommand?.("copy") === true;
  } catch {
    return false;
  }
}

function useReceipt(id) {
  const [state, setState] = useState({ status: "loading", receipt: null, error: null });
  const load = useCallback(async () => {
    if (!isReceiptId(id)) {
      setState({ status: "not_found", receipt: null, error: null });
      return;
    }
    setState((prev) => ({ ...prev, status: "loading" }));
    try {
      const receipt = await api.getReceipt(id);
      setState({ status: "ready", receipt, error: null });
    } catch (err) {
      setState({ status: err?.status === 404 ? "not_found" : "error", receipt: null, error: err?.message || "Request failed" });
    }
  }, [id]);
  useEffect(() => {
    load();
  }, [load]);
  return { ...state, reload: load };
}

const STATE_STYLES = {
  verified: { cls: "border-teal-light/40 bg-teal/15 text-teal-light", Icon: CheckCircle2 },
  failed: { cls: "border-orange/40 bg-orange/10 text-orange", Icon: CircleSlash },
  unchecked: { cls: "border-grey-mid/30 bg-white/5 text-grey-light", Icon: HelpCircle },
};

function Explorer({ href, children }) {
  if (!isExplorerUrl(href)) return null;
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-1.5 rounded-full border border-teal-light/30 px-3 py-1 text-xs text-teal-light hover:text-white"
    >
      {children}
      <ExternalLink className="h-3 w-3" aria-hidden="true" />
    </a>
  );
}

function Verification({ receipt }) {
  const state = verificationState(receipt);
  const { cls, Icon } = STATE_STYLES[state.key];
  return (
    <div className={`flex items-start gap-3 rounded-[16px] border p-4 ${cls}`} data-testid="receipt-verification" data-state={state.key}>
      <Icon className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
      <div>
        <div className="text-sm font-semibold">{state.label}</div>
        <p className="mt-1 text-xs text-grey-light">{receipt.verification?.reason ?? "No verification data"}</p>
      </div>
    </div>
  );
}

function ShareBar({ receipt, url }) {
  const [status, setStatus] = useState("");
  const links = shareLinks(receipt, url);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <button
        type="button"
        onClick={async () => setStatus((await copyText(url)) ? "Link copied" : "Couldn't copy: copy the address bar")}
        className="inline-flex items-center gap-1.5 rounded-full bg-teal/30 px-3 py-1.5 text-xs text-white hover:bg-teal/50"
      >
        <Link2 className="h-3.5 w-3.5" aria-hidden="true" /> Copy link
      </button>
      <a href={links.x} target="_blank" rel="noopener noreferrer" className="rounded-full border border-white/15 px-3 py-1.5 text-xs text-white hover:border-white/40">
        Share on X
      </a>
      <a href={links.linkedin} target="_blank" rel="noopener noreferrer" className="rounded-full border border-white/15 px-3 py-1.5 text-xs text-white hover:border-white/40">
        Share on LinkedIn
      </a>
      <span className="text-xs text-grey-mid" role="status" aria-live="polite">
        {status}
      </span>
    </div>
  );
}

function BadgeEmbed({ id, receipt }) {
  const [status, setStatus] = useState("");
  const textareaRef = useRef(null);
  const badge = receiptBadgeUrl(id);
  const snippet = buildBadgeSnippet({ id, receipt });
  return (
    <div>
      {badge && <img src={badge} alt={`Receipt badge: ${placeName(receipt)}`} height="22" data-testid="receipt-badge" />}
      <label className="mt-3 block text-xs text-grey-mid">
        Embed code
        <textarea
          ref={textareaRef}
          readOnly
          rows={3}
          value={snippet}
          onFocus={(e) => e.target.select()}
          data-testid="receipt-badge-snippet"
          className="mt-1 w-full rounded-[10px] border border-grey-dark/70 bg-navy p-2 font-mono text-[11px] text-grey-light"
        />
      </label>
      <div className="mt-2 flex items-center gap-3">
        <button
          type="button"
          onClick={async () => setStatus((await copyText(snippet, textareaRef.current)) ? "Copied to clipboard" : "Couldn't copy: select the text and copy it")}
          className="rounded-full bg-teal/30 px-3 py-1 text-xs text-white hover:bg-teal/50"
        >
          Copy code
        </button>
        <span className="text-xs text-grey-mid" role="status" aria-live="polite">
          {status}
        </span>
      </div>
    </div>
  );
}

function Row({ label, children }) {
  return (
    <>
      <dt className="text-grey-mid">{label}</dt>
      <dd className="break-all text-grey-light">{children}</dd>
    </>
  );
}

function ReceiptView({ id, receipt }) {
  const canonical = receipt.receipt_id || id;
  const url = receiptPageUrl(canonical) || receiptPageUrl(id);
  const amount = receiptMoney(receipt.amount_usd);
  return (
    <div className="mt-6 space-y-5" data-testid="receipt">
      <header>
        <div className="font-mono text-[10px] uppercase tracking-[0.3em] text-teal-light">Donation receipt</div>
        <h1 className="mt-1 text-3xl font-bold text-white">
          {amount ?? "No data"} to {placeName(receipt)}
        </h1>
        {receipt.round_title && <p className="mt-1 text-sm text-grey-mid">{receipt.round_title}</p>}
      </header>

      <Verification receipt={receipt} />

      <section className="rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-5">
        <dl className="grid gap-2 text-xs sm:grid-cols-[10rem_1fr]">
          <Row label="Recorded">{formatDate(receipt.timestamp, { withTime: true, empty: "No data" })}</Row>
          <Row label="Round">
            {receipt.region_id ? (
              <Link to={`/region/${encodeURIComponent(receipt.region_id)}`} className="hover:text-teal-light">
                {receipt.region_name || titleCase(receipt.region_id)}
              </Link>
            ) : (
              receipt.round_id
            )}
          </Row>
          <Row label="Record type">{recordTypeLabel(receipt.record_type)}</Row>
          {receipt.contribution_id && <Row label="Contribution id"><span className="font-mono">{receipt.contribution_id}</span></Row>}
          <Row label={receipt.on_chain ? "Record signature" : "Ledger id"}>
            <span className="font-mono" data-testid="receipt-tx">{receipt.tx_hash}</span>
          </Row>
          {receipt.payment_tx && (
            <Row label="Solana Pay transfer">
              <span className="font-mono" data-testid="receipt-payment-tx">{receipt.payment_tx}</span>
            </Row>
          )}
        </dl>
        <div className="mt-4 flex flex-wrap gap-2">
          <Explorer href={receipt.explorer_url}>View record on Solana Explorer (devnet)</Explorer>
          <Explorer href={receipt.payment_explorer_url}>View payment on Solana Explorer (devnet)</Explorer>
        </div>
        {!receipt.on_chain && (
          <p className="mt-3 text-xs text-grey-mid">
            This contribution is in THRESHOLD's local ledger only, so there is no explorer link.
          </p>
        )}
      </section>

      {url && (
        <section className="rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-5">
          <h2 className="mb-3 text-xs uppercase tracking-[0.16em] text-grey-mid">Share</h2>
          <ShareBar receipt={receipt} url={url} />
          <p className="mt-2 text-[11px] text-grey-mid">Share buttons open X or LinkedIn with a draft; nothing is posted for you.</p>
        </section>
      )}

      <section className="rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-5">
        <h2 className="mb-3 text-xs uppercase tracking-[0.16em] text-grey-mid">Badge</h2>
        <BadgeEmbed id={canonical} receipt={receipt} />
      </section>
    </div>
  );
}

export default function ReceiptPage() {
  const { receiptId } = useParams();
  const { status, receipt, error, reload } = useReceipt(receiptId);

  return (
    <div className="mx-auto w-full max-w-3xl p-6 md:p-8">
      <Link to="/ledger" className="text-xs text-grey-mid hover:text-white">
        ← Public ledger
      </Link>
      {status === "loading" && !receipt && (
        <div className="p-8 text-center text-sm text-grey-mid" role="status">
          Loading receipt…
        </div>
      )}
      {status === "not_found" && (
        <div className="mt-6 rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-8 text-center text-sm text-grey-mid" data-testid="receipt-not-found">
          <p>No receipt with this id yet.</p>
          <p className="mt-2 text-xs">A card payment shows up here once Stripe confirms it, which can take a moment.</p>
          <button type="button" onClick={reload} className="mt-4 inline-flex items-center gap-1.5 rounded-full border border-white/15 px-3 py-1.5 text-xs text-white">
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" /> Try again
          </button>
        </div>
      )}
      {status === "error" && (
        <div role="alert" className="mt-6 rounded-[24px] border border-red-alert/30 bg-red-alert/10 p-6 text-sm text-red-300">
          Couldn't load this receipt: {error}
          <button type="button" onClick={reload} className="ml-3 underline">
            Retry
          </button>
        </div>
      )}
      {receipt && <ReceiptView id={receiptId} receipt={receipt} />}
    </div>
  );
}
