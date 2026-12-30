import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, BadgeCheck, ExternalLink } from "lucide-react";

import { ngoApi } from "../utils/ngo";
import { formatDate, safeHttpUrl } from "../utils/format";
import { ErrorState } from "./ImpactPage";

const NO_DATA = "No data";

function Row({ label, children }) {
  return (
    <>
      <dt className="text-grey-mid">{label}</dt>
      <dd className="text-white">{children}</dd>
    </>
  );
}

/** /ngos/:ngoId: one verified NGO's public profile (no contact details). */
export default function NgoProfilePage() {
  const { ngoId } = useParams();
  const [ngo, setNgo] = useState(null);
  const [status, setStatus] = useState("loading");

  const load = useCallback(async () => {
    setStatus("loading");
    try {
      setNgo(await ngoApi.get(ngoId));
      setStatus("ready");
    } catch (err) {
      setStatus(err?.status === 404 ? "missing" : "error");
    }
  }, [ngoId]);

  useEffect(() => {
    load();
  }, [load]);

  const website = safeHttpUrl(ngo?.website);
  const propublica = safeHttpUrl(ngo?.propublica_url);

  return (
    <div className="mx-auto w-full max-w-4xl p-6 md:p-8">
      <Link to="/ngos" className="inline-flex items-center gap-1 text-sm text-teal-light hover:text-white">
        <ArrowLeft className="h-4 w-4" aria-hidden="true" /> All NGOs
      </Link>
      {status === "loading" && (
        <div className="p-8 text-center text-sm text-grey-mid" role="status">
          Loading…
        </div>
      )}
      {status === "missing" && (
        <div className="mt-6 rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-8 text-center text-sm text-grey-mid" data-testid="ngo-missing">
          This NGO is not in the directory. Only verified NGOs have a public profile.
        </div>
      )}
      {status === "error" && <ErrorState message="Couldn't load this NGO." onRetry={load} testId="ngo-profile-error" />}
      {status === "ready" && ngo && (
        <article className="mt-4">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-3xl font-bold text-white">{ngo.name}</h1>
            <span className="flex items-center gap-1 rounded-full border border-teal-light/30 px-2 py-0.5 text-xs text-teal-light">
              <BadgeCheck className="h-3.5 w-3.5" aria-hidden="true" /> Verified {ngo.verified_at ? formatDate(ngo.verified_at) : ""}
            </span>
          </div>
          <p className="mt-3 whitespace-pre-line text-sm text-grey-light" data-testid="ngo-description">
            {ngo.description || "No description yet."}
          </p>

          <h2 className="mt-6 text-xs font-bold uppercase tracking-[0.2em] text-grey-mid">Regions</h2>
          <ul className="mt-2 flex flex-wrap gap-2">
            {ngo.regions.map((r) => (
              <li key={r.id}>
                <Link to={`/region/${encodeURIComponent(r.id)}`} className="rounded-full bg-white/5 px-3 py-1 text-sm text-white hover:text-teal-light">
                  {r.name || r.id}
                </Link>
              </li>
            ))}
          </ul>

          <h2 className="mt-6 text-xs font-bold uppercase tracking-[0.2em] text-grey-mid">Organisation</h2>
          <dl className="mt-2 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm" data-testid="ngo-facts">
            <Row label="EIN">
              <span className="font-mono">{ngo.ein}</span>
            </Row>
            <Row label="IRS name">{ngo.irs_name || NO_DATA}</Row>
            <Row label="Location">{[ngo.city, ngo.state].filter(Boolean).join(", ") || NO_DATA}</Row>
            <Row label="NTEE code">{ngo.ntee_code || NO_DATA}</Row>
            <Row label="Website">
              {website ? (
                <a href={website} target="_blank" rel="noreferrer noopener" className="text-teal-light hover:text-white">
                  {ngo.website}
                </a>
              ) : (
                NO_DATA
              )}
            </Row>
            <Row label="IRS record">
              {propublica ? (
                <a href={propublica} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 text-teal-light hover:text-white">
                  ProPublica Nonprofit Explorer <ExternalLink className="h-3 w-3" aria-hidden="true" />
                </a>
              ) : (
                NO_DATA
              )}
            </Row>
          </dl>

          <h2 className="mt-6 text-xs font-bold uppercase tracking-[0.2em] text-grey-mid">Payout wallet (Solana devnet)</h2>
          <p className="mt-2 break-all font-mono text-sm text-white" data-testid="ngo-wallet">
            {ngo.wallet}
          </p>
          <details className="mt-2 text-xs text-grey-mid">
            <summary className="cursor-pointer">Wallet ownership proof</summary>
            <p className="mt-2">
              The NGO signed this message with the wallet's key (ed25519, signMessage). Anyone can check the signature
              against the wallet address.
            </p>
            <pre className="mt-2 overflow-x-auto rounded-md bg-black/30 p-2 text-[11px] text-grey-light">{ngo.wallet_proof?.message}</pre>
            <p className="mt-1 break-all font-mono text-[11px]">Signature: {ngo.wallet_proof?.signature}</p>
          </details>
        </article>
      )}
    </div>
  );
}
