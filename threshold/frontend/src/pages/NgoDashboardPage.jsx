import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, Download, LogOut, Wallet } from "lucide-react";

import { api } from "../utils/api";
import {
  KIND_LABEL,
  MAX_DESCRIPTION,
  MAX_REGIONS,
  STATUS_LABEL,
  buildSignInMessage,
  clearNgoSession,
  downloadDonationsCsv,
  getNgoSession,
  isHttpUrl,
  ngoApi,
  setNgoSession,
} from "../utils/ngo";
import { formatAlertLevel, formatDate, formatMoney, formatNumber } from "../utils/format";
import { receiptPath } from "../utils/receipt";
import { connectWallet, getInjectedProvider, shortKey, signText } from "../utils/solanaWallet";
import { NO_WALLET_MESSAGE } from "./VotePage";

const NO_DATA = "No data";
const card = "rounded-[20px] border border-grey-dark/70 bg-white/[0.03] p-5";
const h2 = "text-xs font-bold uppercase tracking-[0.2em] text-grey-mid";
const usd = (v) => formatMoney(v, { empty: NO_DATA });

function SignIn({ onSignedIn, notice }) {
  const [provider] = useState(() => getInjectedProvider());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const signIn = async () => {
    setBusy(true);
    setError(null);
    try {
      const wallet = await connectWallet(provider);
      const { nonce, issued } = await ngoApi.getNonce();
      const signature = await signText(provider, buildSignInMessage({ wallet, nonce, issued }));
      const session = await ngoApi.signIn({ wallet, nonce, issued, signature });
      setNgoSession({ token: session.token, expires_at: session.expires_at, ngo_id: session.ngo.id });
      onSignedIn();
    } catch (err) {
      setError(
        err?.status === 404
          ? "No NGO is registered with this wallet. Register first, or connect the wallet you registered with."
          : err?.message || "Sign-in did not work"
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={`${card} mt-6 max-w-xl`} data-testid="ngo-signin">
      {notice && (
        <p className="mb-3 text-sm text-orange" role="status">
          {notice}
        </p>
      )}
      <p className="text-sm text-grey-light">
        Sign in by signing a one-time message with the wallet your NGO registered. It costs nothing and sends nothing on
        chain. The session lasts a short while and is kept only in this browser tab.
      </p>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        {!provider ? (
          <p className="text-sm text-white" role="status" data-testid="no-wallet">
            No Solana wallet found in this browser. {NO_WALLET_MESSAGE}, then reload this page.
          </p>
        ) : (
          <button
            type="button"
            onClick={signIn}
            disabled={busy}
            className="inline-flex items-center gap-2 rounded-full bg-teal px-4 py-2 text-sm font-semibold text-white hover:bg-teal-light disabled:opacity-50"
          >
            <Wallet className="h-4 w-4" aria-hidden="true" /> {busy ? "Waiting for your wallet…" : "Sign in with wallet"}
          </button>
        )}
        <Link to="/ngo/register" className="text-sm text-teal-light hover:text-white">
          Register your NGO
        </Link>
      </div>
      {error && (
        <p className="mt-3 text-sm text-orange" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

function StatusBanner({ ngo, payoutActive }) {
  const tone =
    ngo.status === "verified"
      ? "border-teal/40 bg-teal/10"
      : ngo.status === "pending"
        ? "border-orange/40 bg-orange/10"
        : "border-red-500/40 bg-red-500/10";
  return (
    <div className={`mt-4 rounded-2xl border p-4 text-sm text-white ${tone}`} data-testid="ngo-status">
      <div className="font-semibold">{STATUS_LABEL[ngo.status] || ngo.status}</div>
      <div className="mt-1 text-grey-light">
        {ngo.status === "verified" &&
          (payoutActive ? "Your profile is public and your wallet is a payout wallet for rounds in your regions." : "Your profile is public.")}
        {ngo.status === "pending" &&
          (ngo.ein_check === "matched"
            ? "Your EIN matched ProPublica's IRS data. An admin will review your application."
            : "ProPublica could not be reached to check your EIN. An admin will re-check it.")}
        {(ngo.status === "rejected" || ngo.status === "revoked") && (ngo.status_reason ? `Reason: ${ngo.status_reason}` : "No reason given.")}
      </div>
    </div>
  );
}

function EditForm({ ngo, regions, onSaved }) {
  const [description, setDescription] = useState(ngo.description || "");
  const [website, setWebsite] = useState(ngo.website || "");
  const [picked, setPicked] = useState(ngo.regions.map((r) => r.id));
  const [error, setError] = useState(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);

  const toggle = (id) => setPicked((p) => (p.includes(id) ? p.filter((r) => r !== id) : [...p, id]));

  const save = async (e) => {
    e.preventDefault();
    setSaved(false);
    if (!isHttpUrl(website)) return setError("Website must be an http(s) address, like https://example.org.");
    if (picked.length < 1 || picked.length > MAX_REGIONS) return setError(`Pick 1 to ${MAX_REGIONS} regions.`);
    setError(null);
    setBusy(true);
    try {
      const updated = await ngoApi.update({ description: description.trim() || null, website: website.trim(), regions: picked });
      setSaved(true);
      onSaved(updated);
    } catch (err) {
      setError(err?.message || "Could not save");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={save} className="space-y-3" aria-label="Edit profile" noValidate>
      <div>
        <label htmlFor="edit-description" className="block text-xs uppercase tracking-wider text-grey-mid">
          Description
        </label>
        <textarea
          id="edit-description"
          rows={4}
          maxLength={MAX_DESCRIPTION}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          className="w-full rounded-md border border-grey-dark bg-navy px-3 py-2 text-sm text-white"
        />
      </div>
      <div>
        <label htmlFor="edit-website" className="block text-xs uppercase tracking-wider text-grey-mid">
          Website
        </label>
        <input
          id="edit-website"
          value={website}
          onChange={(e) => setWebsite(e.target.value)}
          className="w-full rounded-md border border-grey-dark bg-navy px-3 py-2 text-sm text-white"
        />
      </div>
      <fieldset>
        <legend className="block text-xs uppercase tracking-wider text-grey-mid">Regions</legend>
        <div className="mt-1 grid gap-1 sm:grid-cols-2">
          {regions.map((r) => (
            <label key={r.id} className="flex items-center gap-2 text-sm text-white">
              <input type="checkbox" checked={picked.includes(r.id)} onChange={() => toggle(r.id)} className="accent-teal-light" />
              {r.name}
            </label>
          ))}
        </div>
      </fieldset>
      {error && (
        <p className="text-sm text-orange" role="alert">
          {error}
        </p>
      )}
      {saved && (
        <p className="text-sm text-teal-light" role="status">
          Saved.
        </p>
      )}
      <button type="submit" disabled={busy} className="rounded-full bg-teal px-4 py-2 text-sm font-semibold text-white hover:bg-teal-light disabled:opacity-50">
        {busy ? "Saving…" : "Save changes"}
      </button>
    </form>
  );
}

function DonationsTable({ donations }) {
  if (!donations.length) {
    return (
      <p className="text-sm text-grey-mid" data-testid="no-donations">
        No donations yet.
      </p>
    );
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm" data-testid="donations-table">
        <thead className="text-xs uppercase text-grey-mid">
          <tr>
            <th className="py-1 pr-3 font-medium">Date</th>
            <th className="py-1 pr-3 font-medium">Type</th>
            <th className="py-1 pr-3 font-medium">Amount</th>
            <th className="py-1 pr-3 font-medium">Round · region</th>
            <th className="py-1 font-medium">Receipt</th>
          </tr>
        </thead>
        <tbody>
          {donations.map((d) => {
            const href = receiptPath(d.receipt_id);
            return (
              <tr key={d.receipt_id} className="border-t border-grey-dark/50 text-white" data-testid="donation-row">
                <td className="py-1.5 pr-3 text-grey-light">{formatDate(d.at, { empty: NO_DATA })}</td>
                <td className="py-1.5 pr-3">{KIND_LABEL[d.kind] || d.kind}</td>
                <td className="py-1.5 pr-3 font-mono">{usd(d.amount_usd)}</td>
                <td className="py-1.5 pr-3 text-grey-light">
                  {d.round_title || d.round_id || NO_DATA} · {d.region_name || NO_DATA}
                </td>
                <td className="py-1.5">
                  {href ? (
                    <Link to={href} className="text-teal-light hover:text-white">
                      View receipt
                    </Link>
                  ) : (
                    NO_DATA
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** /ngo: the NGO's own dashboard, behind a wallet-signed sign-in. */
export default function NgoDashboardPage() {
  const [session, setSession] = useState(() => getNgoSession());
  const [notice, setNotice] = useState(null);
  const [data, setData] = useState(null);
  const [status, setStatus] = useState("idle");
  const [allRegions, setAllRegions] = useState([]);
  const [csvError, setCsvError] = useState(null);

  const signOut = useCallback((message = null) => {
    clearNgoSession();
    setSession(null);
    setData(null);
    setNotice(message);
  }, []);

  const load = useCallback(async () => {
    setStatus("loading");
    try {
      setData(await ngoApi.dashboard());
      setStatus("ready");
    } catch (err) {
      if (err?.status === 401) {
        signOut("Your session ended. Sign in again.");
        return;
      }
      setStatus("error");
    }
  }, [signOut]);

  useEffect(() => {
    if (session) load();
  }, [session, load]);

  useEffect(() => {
    api
      .getRegions()
      .then((rows) => setAllRegions(Array.isArray(rows) ? rows : []))
      .catch(() => setAllRegions([]));
  }, []);

  const download = async () => {
    setCsvError(null);
    try {
      await downloadDonationsCsv(getNgoSession());
    } catch (err) {
      if (err?.status === 401) return signOut("Your session ended. Sign in again.");
      setCsvError(err?.message || "Download failed");
    }
  };

  const ngo = data?.ngo;
  return (
    <div className="mx-auto w-full max-w-6xl p-6 md:p-8">
      <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">NGO portal</div>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-3xl font-bold text-white">{ngo ? ngo.name : "NGO dashboard"}</h1>
        {session && (
          <button
            type="button"
            onClick={() => signOut()}
            className="inline-flex items-center gap-1.5 rounded-md border border-grey-dark px-3 py-1.5 text-sm text-grey-mid hover:text-white"
          >
            <LogOut className="h-4 w-4" aria-hidden="true" /> Sign out
          </button>
        )}
      </div>

      {!session && <SignIn notice={notice} onSignedIn={() => setSession(getNgoSession())} />}

      {session && status === "loading" && !data && (
        <div className="p-8 text-center text-sm text-grey-mid" role="status">
          Loading your dashboard…
        </div>
      )}
      {session && status === "error" && (
        <div className="mt-6 rounded-2xl border border-red-500/40 bg-red-500/10 p-4 text-sm text-white" role="alert">
          Couldn't load your dashboard.{" "}
          <button type="button" onClick={load} className="underline">
            Try again
          </button>
        </div>
      )}

      {session && ngo && (
        <>
          <StatusBanner ngo={ngo} payoutActive={data.payout_wallet_active} />
          <p className="mt-2 text-xs text-grey-mid">
            Wallet <span className="font-mono" title={ngo.wallet}>{shortKey(ngo.wallet)}</span> · EIN <span className="font-mono">{ngo.ein}</span>
            {ngo.status === "verified" && (
              <>
                {" "}
                ·{" "}
                <Link to={`/ngos/${encodeURIComponent(ngo.id)}`} className="text-teal-light hover:text-white">
                  Public profile
                </Link>
              </>
            )}
          </p>

          <div className="mt-6 grid gap-6 lg:grid-cols-3">
            <section className={`${card} lg:col-span-2`} aria-label="Donations received">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className={h2}>Donations received</h2>
                <button
                  type="button"
                  onClick={download}
                  className="inline-flex items-center gap-1.5 rounded-md border border-teal/60 px-3 py-1.5 text-sm text-teal-light hover:bg-teal/20"
                >
                  <Download className="h-4 w-4" aria-hidden="true" /> Download CSV
                </button>
              </div>
              <p className="mt-1 text-xs text-grey-mid">{data.donation_sources}</p>
              {csvError && (
                <p className="mt-2 text-sm text-orange" role="alert">
                  {csvError}
                </p>
              )}
              <div className="mt-3 text-2xl font-bold text-white" data-testid="donations-total">
                {formatMoney(data.totals.total_usd, { empty: "$0" })}
                <span className="ml-2 text-sm font-normal text-grey-mid">
                  from {data.totals.count} donation{data.totals.count === 1 ? "" : "s"}
                </span>
              </div>
              <div className="mt-4">
                <DonationsTable donations={data.donations} />
              </div>
            </section>

            <section className={card} aria-label="Totals by region">
              <h2 className={h2}>Totals by region</h2>
              {data.totals.by_region.length ? (
                <ul className="mt-3 space-y-2 text-sm" data-testid="region-totals">
                  {data.totals.by_region.map((g) => (
                    <li key={g.region_id || "none"} className="flex justify-between gap-3 text-white">
                      <span>{g.region_name || NO_DATA}</span>
                      <span className="font-mono">
                        {usd(g.amount_usd)} <span className="text-grey-mid">({g.count})</span>
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-3 text-sm text-grey-mid">No donations yet.</p>
              )}
            </section>

            <section className={`${card} lg:col-span-2`} aria-label="Your regions">
              <h2 className={h2}>Your regions</h2>
              <div className="mt-3 overflow-x-auto">
                <table className="w-full text-left text-sm" data-testid="ngo-regions">
                  <thead className="text-xs uppercase text-grey-mid">
                    <tr>
                      <th className="py-1 pr-3 font-medium">Region</th>
                      <th className="py-1 pr-3 font-medium">Risk score</th>
                      <th className="py-1 pr-3 font-medium">Alert</th>
                      <th className="py-1 pr-3 font-medium">Funding gap</th>
                      <th className="py-1 font-medium">Data as of</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.regions.map((r) => (
                      <tr key={r.id} className="border-t border-grey-dark/50 text-white">
                        <td className="py-1.5 pr-3">
                          <Link to={`/region/${encodeURIComponent(r.id)}`} className="hover:text-teal-light">
                            {r.name}
                          </Link>
                        </td>
                        <td className="py-1.5 pr-3 font-mono">{formatNumber(r.threshold_proximity_score, 1, { empty: NO_DATA })}</td>
                        <td className="py-1.5 pr-3">{formatAlertLevel(r.alert_level)}</td>
                        <td className="py-1.5 pr-3 font-mono">{usd(r.funding_gap)}</td>
                        <td className="py-1.5 text-grey-light">{formatDate(r.data_as_of, { empty: NO_DATA })}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            <section className={card} aria-label="Active alerts">
              <h2 className={h2}>Active alerts</h2>
              {data.alerts.length ? (
                <ul className="mt-3 space-y-3 text-sm" data-testid="ngo-alerts">
                  {data.alerts.map((a) => (
                    <li key={a.region_id} className="flex gap-2 text-white">
                      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-orange" aria-hidden="true" />
                      <div>
                        <div>
                          {a.region_name}: {formatAlertLevel(a.alert_level)}
                          {a.threshold_proximity_score != null && ` (score ${formatNumber(a.threshold_proximity_score, 1)})`}
                        </div>
                        {a.last_crossing_at && (
                          <div className="text-xs text-grey-mid">
                            Crossed {formatNumber(a.last_crossing_threshold, 1)} on {formatDate(a.last_crossing_at)} (score{" "}
                            {formatNumber(a.last_crossing_score, 1)})
                          </div>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-3 text-sm text-grey-mid">No active alerts in your regions.</p>
              )}
            </section>

            <section className={`${card} lg:col-span-3`} aria-label="Profile">
              <h2 className={h2}>Profile</h2>
              <p className="mt-1 text-xs text-grey-mid">
                Contact email (never public): {ngo.contact_email || "none given"}
              </p>
              <div className="mt-3">
                {ngo.editable ? (
                  <EditForm key={ngo.updated_at} ngo={ngo} regions={allRegions} onSaved={() => load()} />
                ) : (
                  <p className="text-sm text-grey-mid">This profile is {ngo.status} and can no longer be edited.</p>
                )}
              </div>
            </section>
          </div>
        </>
      )}
    </div>
  );
}
