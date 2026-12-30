import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { CheckCircle2, Info, Wallet } from "lucide-react";

import { api } from "../utils/api";
import { MAX_DESCRIPTION, buildRegistrationMessage, ngoApi, normalizeEin, validateNgoForm } from "../utils/ngo";
import { connectWallet, getInjectedProvider, shortKey, signText } from "../utils/solanaWallet";
import { NO_WALLET_MESSAGE } from "./VotePage";

const input = "w-full rounded-md border border-grey-dark bg-navy px-3 py-2 text-sm text-white";
const labelCls = "block text-xs uppercase tracking-wider text-grey-mid";

function FieldError({ id, message }) {
  if (!message) return null;
  return (
    <p id={id} className="mt-1 text-xs text-orange" role="alert">
      {message}
    </p>
  );
}

const EMPTY = { legal_name: "", ein: "", website: "", contact_email: "", description: "", regions: [] };

/** /ngo/register: a charity applies with its EIN and proves it owns its Solana wallet. */
export default function NgoRegisterPage() {
  const [provider] = useState(() => getInjectedProvider());
  const [wallet, setWallet] = useState(null);
  const [regions, setRegions] = useState([]);
  const [form, setForm] = useState(EMPTY);
  const [errors, setErrors] = useState({});
  const [phase, setPhase] = useState("idle"); // idle | signing | done
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);

  useEffect(() => {
    api
      .getRegions()
      .then((rows) => setRegions(Array.isArray(rows) ? rows : []))
      .catch(() => setRegions([]));
  }, []);

  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const toggleRegion = (id) =>
    setForm((f) => ({ ...f, regions: f.regions.includes(id) ? f.regions.filter((r) => r !== id) : [...f.regions, id] }));

  const connect = async () => {
    setError(null);
    try {
      setWallet(await connectWallet(provider));
    } catch (err) {
      setError(err?.message || "The wallet did not connect");
    }
  };

  const submit = async (e) => {
    e.preventDefault();
    const found = validateNgoForm(form);
    setErrors(found);
    if (Object.keys(found).length || !wallet) return;
    setError(null);
    setPhase("signing");
    try {
      const ein = normalizeEin(form.ein);
      const { nonce, issued } = await ngoApi.getNonce();
      const signature = await signText(provider, buildRegistrationMessage({ ein, wallet, nonce, issued }));
      const body = await ngoApi.register({
        legal_name: form.legal_name.trim(),
        ein,
        website: form.website.trim(),
        regions: form.regions,
        contact_email: form.contact_email.trim() || null,
        description: form.description.trim() || null,
        wallet,
        nonce,
        issued,
        signature,
      });
      setResult(body);
      setPhase("done");
    } catch (err) {
      setPhase("idle");
      setError(err?.message || "The application did not go through");
    }
  };

  if (phase === "done" && result) {
    return (
      <div className="mx-auto w-full max-w-3xl p-6 md:p-8">
        <div className="rounded-[24px] border border-teal/40 bg-teal/10 p-6" role="status" data-testid="ngo-registered">
          <CheckCircle2 className="h-6 w-6 text-teal-light" aria-hidden="true" />
          <h1 className="mt-2 text-2xl font-bold text-white">Application received</h1>
          <p className="mt-2 text-sm text-grey-light">{result.message}</p>
          <dl className="mt-4 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm">
            <dt className="text-grey-mid">Status</dt>
            <dd className="text-white">Pending review</dd>
            <dt className="text-grey-mid">IRS name (ProPublica)</dt>
            <dd className="text-white">{result.ngo.irs_name || "No data"}</dd>
            <dt className="text-grey-mid">Location</dt>
            <dd className="text-white">{[result.ngo.city, result.ngo.state].filter(Boolean).join(", ") || "No data"}</dd>
            <dt className="text-grey-mid">NTEE code</dt>
            <dd className="text-white">{result.ngo.ntee_code || "No data"}</dd>
          </dl>
          <Link to="/ngo" className="mt-5 inline-block rounded-full bg-teal px-4 py-2 text-sm font-semibold text-white hover:bg-teal-light">
            Go to the NGO dashboard
          </Link>
        </div>
      </div>
    );
  }

  const ein = normalizeEin(form.ein);
  return (
    <div className="mx-auto w-full max-w-3xl p-6 md:p-8">
      <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">NGO portal</div>
      <h1 className="mt-2 text-3xl font-bold text-white">Register your NGO</h1>
      <p className="mt-3 text-sm text-grey-mid">
        US charities only for now. We check your EIN against ProPublica's Nonprofit Explorer (IRS data) and you prove you
        own your Solana wallet by signing a short message. An admin reviews every application before it appears in the
        directory. Once verified, your wallet can receive funding-round payouts on devnet.
      </p>
      <div className="mt-3 flex items-start gap-2 rounded-2xl border border-orange/30 bg-orange/10 p-3 text-xs text-white">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-orange" aria-hidden="true" />
        <p>
          We store only public organisation details. The contact email is optional, is only for the THRESHOLD team to
          reach you and is never shown publicly. Signing costs nothing and sends nothing on chain.
        </p>
      </div>

      <form onSubmit={submit} className="mt-6 space-y-4" aria-label="NGO registration" noValidate>
        <div>
          <label htmlFor="ngo-name" className={labelCls}>
            Legal name (as the IRS has it)
          </label>
          <input id="ngo-name" className={input} value={form.legal_name} onChange={set("legal_name")} aria-describedby="ngo-name-err" />
          <FieldError id="ngo-name-err" message={errors.legal_name} />
        </div>
        <div>
          <label htmlFor="ngo-ein" className={labelCls}>
            EIN
          </label>
          <input id="ngo-ein" className={input} value={form.ein} onChange={set("ein")} placeholder="12-3456789" inputMode="numeric" aria-describedby="ngo-ein-err" />
          <FieldError id="ngo-ein-err" message={errors.ein} />
        </div>
        <div>
          <label htmlFor="ngo-website" className={labelCls}>
            Website
          </label>
          <input id="ngo-website" className={input} value={form.website} onChange={set("website")} placeholder="https://" aria-describedby="ngo-website-err" />
          <FieldError id="ngo-website-err" message={errors.website} />
        </div>
        <fieldset>
          <legend className={labelCls}>Regions you work in</legend>
          <div className="mt-2 grid gap-2 sm:grid-cols-2">
            {regions.map((r) => (
              <label key={r.id} className="flex items-center gap-2 text-sm text-white">
                <input type="checkbox" checked={form.regions.includes(r.id)} onChange={() => toggleRegion(r.id)} className="accent-teal-light" />
                {r.name}
              </label>
            ))}
            {regions.length === 0 && <p className="text-sm text-grey-mid">No data: the region list did not load.</p>}
          </div>
          <FieldError id="ngo-regions-err" message={errors.regions} />
        </fieldset>
        <div>
          <label htmlFor="ngo-email" className={labelCls}>
            Contact email (optional, never public)
          </label>
          <input id="ngo-email" type="email" className={input} value={form.contact_email} onChange={set("contact_email")} aria-describedby="ngo-email-err" />
          <FieldError id="ngo-email-err" message={errors.contact_email} />
        </div>
        <div>
          <label htmlFor="ngo-description" className={labelCls}>
            Description (optional)
          </label>
          <textarea
            id="ngo-description"
            rows={4}
            maxLength={MAX_DESCRIPTION}
            className={input}
            value={form.description}
            onChange={set("description")}
            aria-describedby="ngo-description-err"
          />
          <FieldError id="ngo-description-err" message={errors.description} />
        </div>

        <div className="rounded-2xl border border-grey-dark/80 bg-white/[0.03] p-4" data-testid="ngo-wallet-step">
          <div className="flex flex-wrap items-center gap-3 text-sm text-white">
            <Wallet className="h-5 w-5 text-teal-light" aria-hidden="true" />
            {!provider && (
              <span role="status" data-testid="no-wallet">
                No Solana wallet found in this browser. {NO_WALLET_MESSAGE}, then reload this page.
              </span>
            )}
            {provider && !wallet && (
              <button type="button" onClick={connect} className="rounded-full bg-teal px-4 py-2 font-semibold text-white hover:bg-teal-light">
                Connect wallet
              </button>
            )}
            {wallet && (
              <span data-testid="wallet-connected">
                Payout wallet: <span className="font-mono" title={wallet}>{shortKey(wallet)}</span>
              </span>
            )}
          </div>
          {wallet && ein && (
            <div className="mt-3 text-xs text-grey-mid">
              Your wallet will be asked to sign:
              <pre className="mt-1 overflow-x-auto rounded-md bg-black/30 p-2 text-[11px] text-grey-light" data-testid="message-preview">
                {buildRegistrationMessage({ ein, wallet, nonce: "<from the server>", issued: "<server time>" })}
              </pre>
            </div>
          )}
        </div>

        {error && (
          <p className="text-sm text-orange" role="alert" data-testid="ngo-register-error">
            {error}
          </p>
        )}
        <button
          type="submit"
          disabled={!wallet || phase === "signing"}
          className="rounded-full bg-teal px-5 py-2 text-sm font-semibold text-white hover:bg-teal-light disabled:cursor-not-allowed disabled:opacity-50"
        >
          {phase === "signing" ? "Waiting for your wallet…" : "Sign and apply"}
        </button>
      </form>
    </div>
  );
}
