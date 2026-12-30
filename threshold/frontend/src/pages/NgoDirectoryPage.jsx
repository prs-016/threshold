import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { BadgeCheck, Building2 } from "lucide-react";

import { api } from "../utils/api";
import { ngoApi } from "../utils/ngo";
import { safeHttpUrl } from "../utils/format";
import { shortKey } from "../utils/solanaWallet";
import { ErrorState } from "./ImpactPage";

export function NgoCard({ ngo }) {
  const location = [ngo.city, ngo.state].filter(Boolean).join(", ");
  const website = safeHttpUrl(ngo.website);
  return (
    <li className="rounded-[20px] border border-teal/30 bg-teal/5 p-4" data-testid="ngo-card">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <Link to={`/ngos/${encodeURIComponent(ngo.id)}`} className="text-lg font-medium text-white hover:text-teal-light">
            {ngo.name}
          </Link>
          <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-grey-mid">
            <span className="font-mono">EIN {ngo.ein}</span>
            {location && <span>{location}</span>}
            {ngo.ntee_code && <span>NTEE {ngo.ntee_code}</span>}
          </div>
        </div>
        <span className="flex shrink-0 items-center gap-1 rounded-full border border-teal-light/30 px-2 py-0.5 text-[11px] text-teal-light">
          <BadgeCheck className="h-3.5 w-3.5" aria-hidden="true" /> Verified
        </span>
      </div>
      {ngo.description && <p className="mt-2 line-clamp-3 text-sm text-grey-light">{ngo.description}</p>}
      <div className="mt-2 flex flex-wrap gap-1.5">
        {ngo.regions.map((r) => (
          <span key={r.id} className="rounded-full bg-white/5 px-2 py-0.5 text-[11px] text-grey-light">
            {r.name || r.id}
          </span>
        ))}
      </div>
      <div className="mt-2 flex flex-wrap gap-x-4 text-xs text-grey-mid">
        {website && (
          <a href={website} target="_blank" rel="noreferrer noopener" className="text-teal-light hover:text-white">
            Website
          </a>
        )}
        <span>
          Payout wallet <span className="font-mono" title={ngo.wallet}>{shortKey(ngo.wallet)}</span>
        </span>
      </div>
    </li>
  );
}

/** /ngos: verified NGOs only, optionally filtered by region. */
export default function NgoDirectoryPage() {
  const [regions, setRegions] = useState([]);
  const [regionId, setRegionId] = useState("");
  const [ngos, setNgos] = useState([]);
  const [status, setStatus] = useState("loading");

  useEffect(() => {
    api
      .getRegions()
      .then((rows) => setRegions(Array.isArray(rows) ? rows : []))
      .catch(() => setRegions([]));
  }, []);

  const load = useCallback(async () => {
    setStatus("loading");
    try {
      const rows = await ngoApi.list(regionId || undefined);
      setNgos(Array.isArray(rows) ? rows : []);
      setStatus("ready");
    } catch {
      setStatus("error");
    }
  }, [regionId]);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="mx-auto w-full max-w-5xl p-6 md:p-8">
      <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">Threshold Fund</div>
      <h1 className="mt-2 text-3xl font-bold text-white">NGO directory</h1>
      <p className="mt-3 max-w-3xl text-sm text-grey-mid">
        Charities working in the regions THRESHOLD watches. Each one's EIN was checked against ProPublica's Nonprofit
        Explorer (IRS data), it proved it owns its Solana wallet by signing a message, and an admin approved it. Verified
        NGO wallets can receive funding-round payouts on devnet.
      </p>
      <div className="mt-4 flex flex-wrap items-center gap-3 text-sm">
        <Link to="/ngo/register" className="rounded-full bg-teal px-4 py-2 font-semibold text-white hover:bg-teal-light">
          Register your NGO
        </Link>
        <Link to="/ngo" className="rounded-full border border-teal-light/40 px-4 py-2 text-teal-light hover:bg-teal/10">
          NGO sign in
        </Link>
        <label className="ml-auto flex items-center gap-2 text-grey-mid">
          Region
          <select
            value={regionId}
            onChange={(e) => setRegionId(e.target.value)}
            className="rounded-md border border-grey-dark bg-navy px-2 py-1.5 text-white"
            aria-label="Filter by region"
          >
            <option value="">All regions</option>
            {regions.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="mt-6">
        {status === "loading" && (
          <div className="p-8 text-center text-sm text-grey-mid" role="status">
            Loading NGOs…
          </div>
        )}
        {status === "error" && <ErrorState message="Couldn't load the NGO directory." onRetry={load} testId="ngo-load-error" />}
        {status === "ready" && ngos.length === 0 && (
          <div className="flex flex-col items-center gap-2 rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-8 text-center text-sm text-grey-mid" data-testid="ngo-empty">
            <Building2 className="h-6 w-6" aria-hidden="true" />
            {regionId ? "No verified NGOs work in this region yet." : "No verified NGOs yet."}
          </div>
        )}
        {status === "ready" && ngos.length > 0 && (
          <ul className="grid gap-4 md:grid-cols-2" aria-label="Verified NGOs">
            {ngos.map((ngo) => (
              <NgoCard key={ngo.id} ngo={ngo} />
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
