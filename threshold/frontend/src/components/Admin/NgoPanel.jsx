import { useCallback, useEffect, useState } from "react";

import { STATUS_LABEL, ngoApi } from "../../utils/ngo";
import { safeHttpUrl } from "../../utils/format";
import { shortKey } from "../../utils/solanaWallet";
import { Panel } from "./AdminPanels";
import ResultView from "./ResultView";

const NO_DATA = "No data";
const btn =
  "rounded-md border border-teal/60 px-2.5 py-1 text-xs text-teal-light hover:bg-teal/20 disabled:cursor-not-allowed disabled:opacity-40";
const dangerBtn =
  "rounded-md border border-red-500/60 px-2.5 py-1 text-xs text-red-300 hover:bg-red-500/20 disabled:cursor-not-allowed disabled:opacity-40";

const EIN_CHECK_LABEL = {
  matched: "EIN matched",
  unavailable: "ProPublica unreachable",
  name_mismatch: "IRS name differs",
  not_found: "EIN not found",
};

/**
 * NGO applications: EIN check result from ProPublica, wallet, regions and
 * contact email (admins only). Approve needs a matched EIN; every write goes
 * through the page's confirm dialog.
 */
export default function NgoPanel({ requestWrite, result, refreshKey, onAuthError }) {
  const [state, setState] = useState({ data: null, error: null });
  const [reason, setReason] = useState("");

  const load = useCallback(() => {
    let cancelled = false;
    ngoApi
      .adminList()
      .then((data) => !cancelled && setState({ data, error: null }))
      .catch((error) => {
        if (error?.status === 403) onAuthError?.();
        if (!cancelled) setState({ data: null, error });
      });
    return () => {
      cancelled = true;
    };
  }, [onAuthError]);

  useEffect(() => load(), [load, refreshKey]);

  const ngos = Array.isArray(state.data) ? state.data : [];
  const write = (action, ngo, run, detail) =>
    requestWrite({ panel: "ngos", action, target: `${ngo.name} · EIN ${ngo.ein}`, detail, run });

  return (
    <Panel
      title="NGO applications"
      description="Approve only when ProPublica matched the EIN. A verified NGO's wallet becomes a payout wallet for rounds in its regions; revoking it stops that."
    >
      {state.error ? (
        <p role="alert" className="text-sm text-red-300">
          Could not load NGO applications: {state.error.message}
        </p>
      ) : null}
      <label className="mb-3 block max-w-md text-xs uppercase tracking-wider text-grey-mid">
        Reason for reject or revoke (optional)
        <input
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          maxLength={500}
          className="mt-1 w-full rounded-md border border-grey-dark bg-navy px-3 py-1.5 text-sm normal-case tracking-normal text-white"
        />
      </label>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="text-xs uppercase text-grey-mid">
            <tr>
              <th className="py-1 pr-3">NGO</th>
              <th className="py-1 pr-3">Status</th>
              <th className="py-1 pr-3">EIN check (ProPublica)</th>
              <th className="py-1 pr-3">Regions</th>
              <th className="py-1 pr-3">Wallet · contact</th>
              <th className="py-1 pr-3" />
            </tr>
          </thead>
          <tbody>
            {ngos.map((n) => {
              const website = safeHttpUrl(n.website);
              return (
                <tr key={n.id} data-testid="admin-ngo-row" className="border-t border-grey-dark/40 align-top">
                  <td className="py-1.5 pr-3">
                    <div className="text-white">{n.name}</div>
                    <div className="font-mono text-xs text-grey-mid">EIN {n.ein}</div>
                    {website ? (
                      <a href={website} target="_blank" rel="noreferrer noopener" className="text-xs text-teal-light">
                        {n.website}
                      </a>
                    ) : null}
                  </td>
                  <td className="py-1.5 pr-3">
                    {STATUS_LABEL[n.status] || n.status}
                    {n.status_reason ? <div className="text-xs text-grey-mid">{n.status_reason}</div> : null}
                  </td>
                  <td className="py-1.5 pr-3 text-xs">
                    <div className={n.ein_check === "matched" ? "text-teal-light" : "text-orange"}>{EIN_CHECK_LABEL[n.ein_check] || n.ein_check}</div>
                    <div className="text-grey-mid">IRS name: {n.irs_name || NO_DATA}</div>
                    <div className="text-grey-mid">{[n.city, n.state].filter(Boolean).join(", ") || NO_DATA}</div>
                    <div className="text-grey-mid">
                      NTEE {n.ntee_code || NO_DATA} · 501(c)(3): {n.subsection_code == null ? NO_DATA : n.subsection_code === 3 ? "yes" : "no"}
                    </div>
                    {n.ein_check_detail ? <div className="text-grey-mid">{n.ein_check_detail}</div> : null}
                  </td>
                  <td className="py-1.5 pr-3 text-xs">{n.regions.map((r) => r.name || r.id).join(", ")}</td>
                  <td className="py-1.5 pr-3 text-xs">
                    <div className="font-mono" title={n.wallet}>
                      {shortKey(n.wallet)}
                    </div>
                    <div className="text-grey-mid">{n.contact_email || "no email"}</div>
                  </td>
                  <td className="py-1.5 pr-3">
                    <div className="flex flex-wrap gap-1.5">
                      {n.status === "pending" ? (
                        <>
                          <button type="button" className={btn} onClick={() => write("Re-check EIN on ProPublica", n, () => ngoApi.adminRecheck(n.id))}>
                            Re-check
                          </button>
                          <button
                            type="button"
                            className={btn}
                            disabled={n.ein_check !== "matched"}
                            title={n.ein_check !== "matched" ? "The EIN must match ProPublica first" : undefined}
                            onClick={() =>
                              write("Approve NGO (wallet becomes a payout wallet)", n, () => ngoApi.adminApprove(n.id), `Wallet ${n.wallet}`)
                            }
                          >
                            Approve
                          </button>
                          <button type="button" className={dangerBtn} onClick={() => write("Reject NGO application", n, () => ngoApi.adminReject(n.id, reason.trim()), reason.trim() || undefined)}>
                            Reject
                          </button>
                        </>
                      ) : null}
                      {n.status === "verified" ? (
                        <button type="button" className={dangerBtn} onClick={() => write("Revoke NGO (wallet stops being a payout wallet)", n, () => ngoApi.adminRevoke(n.id, reason.trim()), reason.trim() || undefined)}>
                          Revoke
                        </button>
                      ) : null}
                    </div>
                  </td>
                </tr>
              );
            })}
            {state.data && !ngos.length ? (
              <tr>
                <td colSpan={6} className="py-2 text-grey-mid">
                  No NGO applications yet.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
      <ResultView entry={result} />
    </Panel>
  );
}
