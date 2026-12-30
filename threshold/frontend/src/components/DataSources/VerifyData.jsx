import React, { useEffect, useMemo, useState } from "react";
import { CheckCircle2, ExternalLink, ShieldCheck, XCircle } from "lucide-react";

import { attestationApi, checkProof } from "../../utils/attestation";
import { formatCount, formatDate, safeHttpUrl } from "../../utils/format";

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
const BUTTON =
  "inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border border-teal-light/40 px-3 py-1.5 text-xs text-teal-light hover:bg-teal/10 disabled:opacity-50";
const FIELD = "rounded-lg border border-grey-dark bg-black/30 px-2 py-1.5 text-xs text-white";

const short = (hash) => (hash ? `${hash.slice(0, 10)}…${hash.slice(-6)}` : "No data");

function Check({ ok, children }) {
  const Icon = ok ? CheckCircle2 : XCircle;
  return (
    <li className={`flex items-start gap-2 ${ok ? "text-teal-light" : "text-red-300"}`}>
      <Icon className="mt-0.5 h-3.5 w-3.5 flex-none" aria-hidden="true" />
      <span>
        <span className="sr-only">{ok ? "Pass: " : "Fail: "}</span>
        {children}
      </span>
    </li>
  );
}

function DevnetLink({ run }) {
  const href = safeHttpUrl(run?.explorer_url);
  if (!href) {
    return <span className="text-xs text-grey-mid">Not on chain</span>;
  }
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-xs text-teal-light hover:text-white">
      Devnet memo
      <ExternalLink className="h-3 w-3" aria-hidden="true" />
    </a>
  );
}

/** "Verify" on the Sources page: recent attestation runs and an in-browser proof check. */
export default function VerifyData() {
  const [runs, setRuns] = useState([]);
  const [latest, setLatest] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [choice, setChoice] = useState("");
  const [date, setDate] = useState("");
  const [checking, setChecking] = useState(false);
  const [outcome, setOutcome] = useState(null);

  useEffect(() => {
    let alive = true;
    Promise.allSettled([attestationApi.runs(5), attestationApi.latestRun()]).then(([r, l]) => {
      if (!alive) return;
      if (r.status === "fulfilled") setRuns(Array.isArray(r.value?.items) ? r.value.items : []);
      else if (r.reason?.status !== 404) setLoadError(true);
      if (l.status === "fulfilled") {
        setLatest(l.value);
        const first = l.value?.attestations?.[0];
        if (first) {
          setChoice(first.id);
          setDate(first.date_to ?? "");
        }
      }
      setLoading(false);
    });
    return () => {
      alive = false;
    };
  }, []);

  const attestations = useMemo(() => latest?.attestations ?? [], [latest]);
  const selected = attestations.find((a) => a.id === choice) ?? null;

  function pick(id) {
    setChoice(id);
    const att = attestations.find((a) => a.id === id);
    if (att?.date_to) setDate(att.date_to);
    setOutcome(null);
  }

  async function runCheck(event) {
    event.preventDefault();
    if (!selected || !ISO_DATE.test(date)) return;
    setChecking(true);
    setOutcome(null);
    try {
      const proof = await attestationApi.proof({ source: selected.source, region: selected.region_id, date });
      const result = await checkProof(proof);
      setOutcome({ proof, result });
    } catch (err) {
      setOutcome({ error: err?.detail || err?.message || "The check could not run" });
    } finally {
      setChecking(false);
    }
  }

  return (
    <section className="rounded-[24px] border border-grey-dark/80 bg-white/[0.03]" data-testid="verify-data" aria-labelledby="verify-data-title">
      <div className="border-b border-grey-dark/60 px-5 py-4">
        <h2 id="verify-data-title" className="flex items-center gap-2 text-lg font-semibold text-white">
          <ShieldCheck className="h-4 w-4 text-teal-light" aria-hidden="true" />
          Verify
        </h2>
        <p className="mt-1 max-w-3xl text-xs text-grey-mid">
          After every refresh, the readings each source gave are hashed into a Merkle tree, one per source and region,
          and the combined root is written to Solana devnet when a devnet key is set. Pick a reading below: your browser
          hashes it as it is served now and checks that it still leads to the stored root. Rules and a standalone script
          are in docs/verification.rst.
        </p>
      </div>

      {loading && (
        <div className="p-6 text-center text-sm text-grey-mid" role="status">
          Loading attestation runs…
        </div>
      )}
      {!loading && loadError && runs.length === 0 && (
        <div className="p-6 text-center text-sm text-red-300" role="alert">
          Couldn&apos;t load the attestation runs. Check that the backend is running.
        </div>
      )}
      {!loading && !loadError && runs.length === 0 && (
        <div className="p-6 text-center text-sm text-grey-mid" data-testid="verify-empty">
          No data: no refresh has been fingerprinted yet.
        </div>
      )}

      {runs.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-xs uppercase tracking-[0.16em] text-grey-mid">
              <tr>
                <th className="px-5 py-3 font-medium">Fetched</th>
                <th className="px-5 py-3 font-medium">Run root</th>
                <th className="px-5 py-3 text-right font-medium">Roots</th>
                <th className="px-5 py-3 text-right font-medium">Rows</th>
                <th className="px-5 py-3 font-medium">Devnet</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.run_id} className="border-t border-grey-dark/60" data-testid="attestation-run">
                  <td className="px-5 py-3 font-mono text-xs text-grey-light">{formatDate(run.fetched_at, { withTime: true })}</td>
                  <td className="px-5 py-3 font-mono text-xs text-white" title={run.run_root}>
                    {short(run.run_root)}
                  </td>
                  <td className="px-5 py-3 text-right font-mono text-xs text-white">{formatCount(run.attestation_count)}</td>
                  <td className="px-5 py-3 text-right font-mono text-xs text-white">{formatCount(run.row_count)}</td>
                  <td className="px-5 py-3">
                    <DevnetLink run={run} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {attestations.length > 0 && (
        <form onSubmit={runCheck} className="flex flex-wrap items-end gap-3 border-t border-grey-dark/60 px-5 py-4">
          <label className="flex flex-col gap-1 text-xs text-grey-mid">
            Source and region
            <select className={FIELD} value={choice} onChange={(e) => pick(e.target.value)}>
              {attestations.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.source} · {a.region_id} ({a.row_count} rows)
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-xs text-grey-mid">
            Date
            <input
              type="date"
              className={FIELD}
              value={date}
              min={selected?.date_from ?? undefined}
              max={selected?.date_to ?? undefined}
              onChange={(e) => {
                setDate(e.target.value);
                setOutcome(null);
              }}
            />
          </label>
          <button type="submit" className={BUTTON} disabled={checking || !ISO_DATE.test(date)}>
            {checking ? "Checking…" : "Check proof"}
          </button>
        </form>
      )}

      {outcome?.error && (
        <div className="border-t border-grey-dark/60 px-5 py-4 text-xs text-red-300" role="alert">
          {outcome.error}
        </div>
      )}
      {outcome?.result && (
        <div className="border-t border-grey-dark/60 px-5 py-4 text-xs" data-testid="verify-result" role="status">
          <div className={`font-semibold ${outcome.result.valid && outcome.result.matchesAttested ? "text-teal-light" : "text-red-300"}`}>
            {outcome.result.valid && outcome.result.matchesAttested
              ? "Verified: this reading is exactly what was fetched."
              : "Not verified: see the failed step below."}
          </div>
          <ul className="mt-2 space-y-1">
            <Check ok={outcome.result.hasCurrent}>
              {outcome.result.hasCurrent ? "The reading is stored" : "No data: the reading is no longer stored"}
            </Check>
            {outcome.result.hasCurrent && (
              <Check ok={outcome.result.rootMatches}>
                Hashed in your browser to root <span className="font-mono">{short(outcome.result.computedRoot)}</span>
                {outcome.result.rootMatches ? ", the stored root" : `, not the stored root ${short(outcome.proof.root)}`}
              </Check>
            )}
            <Check ok={outcome.result.runRootMatches}>
              That root leads to run root <span className="font-mono">{short(outcome.proof.run?.run_root)}</span>
            </Check>
          </ul>
          <div className="mt-2 flex flex-wrap items-center gap-3 text-grey-mid">
            <span>Fetched {formatDate(outcome.proof.run?.fetched_at, { withTime: true })}</span>
            <DevnetLink run={outcome.proof.run} />
          </div>
          {outcome.result.canonical && (
            <pre className="mt-2 overflow-x-auto rounded-lg bg-black/40 p-2 font-mono text-[11px] text-grey-light">
              {outcome.result.canonical}
            </pre>
          )}
        </div>
      )}
    </section>
  );
}
