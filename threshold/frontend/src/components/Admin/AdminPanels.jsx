import { useCallback, useEffect, useState } from "react";

import {
  adminApi,
  nextTranche,
  validateImpactScores,
  validateProgressReport,
  validateRoundForm,
} from "../../utils/adminApi";
import ResultView from "./ResultView";

const NO_DATA = "No data";
const show = (v) => (v === null || v === undefined || v === "" ? NO_DATA : String(v));

export function Panel({ title, description, children }) {
  return (
    <section className="rounded-xl border border-grey-dark/60 bg-black/20 p-5">
      <h2 className="text-lg font-semibold text-white">{title}</h2>
      {description ? <p className="mt-1 text-sm text-grey-mid">{description}</p> : null}
      <div className="mt-4">{children}</div>
    </section>
  );
}

const btn =
  "rounded-md border border-teal/60 px-3 py-1.5 text-sm text-teal-light hover:bg-teal/20 disabled:cursor-not-allowed disabled:opacity-40";
const input = "w-full rounded-md border border-grey-dark bg-navy px-3 py-1.5 text-sm text-white";
const label = "block text-xs uppercase tracking-wider text-grey-mid";

/** Loads a public resource; error and loading states are kept per panel. */
function useLoad(loader, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const reload = useCallback(() => {
    let cancelled = false;
    setState((s) => ({ ...s, loading: true }));
    loader()
      .then((data) => !cancelled && setState({ data, error: null, loading: false }))
      .catch((error) => !cancelled && setState({ data: null, error, loading: false }));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => reload(), [reload]);
  return { ...state, reload };
}

function LoadError({ error, what }) {
  if (!error) return null;
  return (
    <p role="alert" className="text-sm text-red-300">
      Could not load {what}: {error.message}
    </p>
  );
}

// ── Data ingestion ───────────────────────────────────────────────────────────
export function IngestionPanel({ requestWrite, result, refreshKey }) {
  const ds = useLoad(() => adminApi.getDataSources(), [refreshKey]);
  const sources = ds.data?.sources || [];
  return (
    <Panel
      title="Data ingestion"
      description="Fetch every real source, store it and rescore. No backtest endpoint exists on the server, so none is offered here."
    >
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className={btn}
          onClick={() =>
            requestWrite({ panel: "ingest", action: "Run ingestion (background)", target: "all data sources", run: () => adminApi.runIngest() })
          }
        >
          Run ingestion
        </button>
        <button
          type="button"
          className={btn}
          onClick={() =>
            requestWrite({
              panel: "ingest",
              action: "Run ingestion and wait",
              target: "all data sources",
              run: () => adminApi.runIngest({ sync: true }),
            })
          }
        >
          Run ingestion and wait
        </button>
        <button type="button" className={btn} onClick={ds.reload}>
          Refresh status
        </button>
      </div>
      <ResultView entry={result} />
      <div className="mt-4">
        <LoadError error={ds.error} what="data sources" />
        {ds.data ? (
          <>
            <p className="text-xs text-grey-mid">
              Database {show(ds.data.database)} · data mode {show(ds.data.data_mode)} · last refresh {show(ds.data.last_data_refresh)} ·
              ingestion {ds.data.ingest_running ? "running" : "idle"}
            </p>
            <div className="mt-2 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs uppercase text-grey-mid">
                  <tr>
                    <th className="py-1 pr-3">Source</th>
                    <th className="py-1 pr-3">Status</th>
                    <th className="py-1 pr-3">Rows</th>
                    <th className="py-1 pr-3">Last success</th>
                    <th className="py-1 pr-3">Last error</th>
                  </tr>
                </thead>
                <tbody>
                  {sources.map((s) => (
                    <tr key={s.source} data-testid="admin-source-row" className="border-t border-grey-dark/40 align-top">
                      <td className="py-1 pr-3 text-white">{s.name || s.source}</td>
                      <td className="py-1 pr-3">{show(s.status)}</td>
                      <td className="py-1 pr-3">{show(s.rows)}</td>
                      <td className="py-1 pr-3">{show(s.last_success)}</td>
                      <td className="py-1 pr-3 text-red-200">{s.last_error || "None"}</td>
                    </tr>
                  ))}
                  {!sources.length ? (
                    <tr>
                      <td colSpan={5} className="py-2 text-grey-mid">
                        {NO_DATA}
                      </td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          </>
        ) : null}
      </div>
    </Panel>
  );
}

// ── Rescore ──────────────────────────────────────────────────────────────────
export function RescorePanel({ requestWrite, result }) {
  return (
    <Panel title="Rescore" description="Recompute every region's threshold score from stored measurements, then evaluate alerts.">
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className={btn}
          onClick={() => requestWrite({ panel: "rescore", action: "Rescore (background)", target: "all regions", run: () => adminApi.rescore() })}
        >
          Rescore
        </button>
        <button
          type="button"
          className={btn}
          onClick={() =>
            requestWrite({ panel: "rescore", action: "Rescore and wait", target: "all regions", run: () => adminApi.rescore({ sync: true }) })
          }
        >
          Rescore and wait
        </button>
      </div>
      <ResultView entry={result} />
    </Panel>
  );
}

// ── Funding rounds ───────────────────────────────────────────────────────────
const emptyRound = { region_id: "", title: "", target_amount: "", deadline: "", partner_ein: "" };

export function FundingPanel({ requestWrite, result, refreshKey }) {
  const rounds = useLoad(() => adminApi.getFundingRounds(), [refreshKey]);
  const regions = useLoad(() => adminApi.getRegions(), []);
  const [form, setForm] = useState(emptyRound);
  const [formErrors, setFormErrors] = useState({});
  const [roundId, setRoundId] = useState("");
  const [report, setReport] = useState({ report_url: "", report_hash: "" });
  const [reportError, setReportError] = useState(null);
  const [scores, setScores] = useState({ pre_score: "", post_score: "" });
  const [scoreError, setScoreError] = useState(null);

  const roundList = Array.isArray(rounds.data) ? rounds.data : [];
  const regionList = Array.isArray(regions.data) ? regions.data : [];
  const selected = roundList.find((r) => r.id === roundId) || null;
  const impact = useLoad(() => (roundId ? adminApi.getImpactRound(roundId) : Promise.resolve(null)), [roundId, refreshKey]);
  const next = impact.data ? nextTranche(impact.data) : null;
  const roundLabel = selected ? `${selected.id} (${selected.title})` : roundId;

  const submitRound = (e) => {
    e.preventDefault();
    const errors = validateRoundForm(form);
    setFormErrors(errors);
    if (Object.keys(errors).length) return;
    const payload = {
      region_id: form.region_id,
      title: form.title.trim(),
      target_amount: Number(form.target_amount),
      deadline: form.deadline,
      ...(form.partner_ein.trim() ? { partner_ein: form.partner_ein.trim() } : {}),
    };
    requestWrite({
      panel: "funding",
      action: "Create funding round",
      target: `${payload.title} · ${payload.region_id} · $${payload.target_amount.toLocaleString("en-US")} by ${payload.deadline}`,
      run: () => adminApi.createRound(payload),
      onDone: () => setForm(emptyRound),
    });
  };

  const submitReport = (e) => {
    e.preventDefault();
    const err = validateProgressReport(report);
    setReportError(err);
    if (err) return;
    const payload = {};
    if (report.report_url.trim()) payload.report_url = report.report_url.trim();
    if (report.report_hash.trim()) payload.report_hash = report.report_hash.trim();
    requestWrite({
      panel: "funding",
      action: "File progress report",
      target: roundLabel,
      detail: payload.report_url ? `Report URL: ${payload.report_url}` : `Report hash: ${payload.report_hash}`,
      run: () => adminApi.fileProgressReport(roundId, payload),
    });
  };

  const submitScores = (e) => {
    e.preventDefault();
    const err = validateImpactScores(scores);
    setScoreError(err);
    if (err) return;
    const payload = { pre_score: Number(scores.pre_score), post_score: Number(scores.post_score) };
    requestWrite({
      panel: "funding",
      action: "Record impact",
      target: roundLabel,
      detail: `Before ${payload.pre_score}, after ${payload.post_score}`,
      run: () => adminApi.recordImpact(roundId, payload),
    });
  };

  const field = (name) => ({
    id: `round-${name}`,
    value: form[name],
    onChange: (e) => setForm((f) => ({ ...f, [name]: e.target.value })),
    "aria-invalid": formErrors[name] ? "true" : undefined,
  });
  const fieldError = (name) =>
    formErrors[name] ? (
      <p role="alert" className="mt-1 text-xs text-red-300">
        {formErrors[name]}
      </p>
    ) : null;

  return (
    <Panel title="Funding rounds" description="Create rounds, release tranches, open rounds on the Solana program and file impact records.">
      <form onSubmit={submitRound} noValidate className="grid gap-3 md:grid-cols-2" aria-label="Create funding round">
        <div>
          <label htmlFor="round-region_id" className={label}>
            Region
          </label>
          <select {...field("region_id")} className={input}>
            <option value="">Pick a region</option>
            {regionList.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name || r.id}
              </option>
            ))}
          </select>
          {fieldError("region_id")}
        </div>
        <div>
          <label htmlFor="round-title" className={label}>
            Title
          </label>
          <input {...field("title")} className={input} maxLength={200} />
          {fieldError("title")}
        </div>
        <div>
          <label htmlFor="round-target_amount" className={label}>
            Target (USD)
          </label>
          <input {...field("target_amount")} type="number" min="1" step="any" className={input} />
          {fieldError("target_amount")}
        </div>
        <div>
          <label htmlFor="round-deadline" className={label}>
            Deadline
          </label>
          <input {...field("deadline")} type="date" className={input} />
          {fieldError("deadline")}
        </div>
        <div>
          <label htmlFor="round-partner_ein" className={label}>
            Partner EIN (optional, must be in the charity registry)
          </label>
          <input {...field("partner_ein")} className={input} maxLength={20} />
          {fieldError("partner_ein")}
        </div>
        <div className="flex items-end">
          <button type="submit" className={btn}>
            Create round
          </button>
        </div>
      </form>

      <div className="mt-6 border-t border-grey-dark/40 pt-4">
        <label htmlFor="admin-round-select" className={label}>
          Round
        </label>
        <LoadError error={rounds.error} what="funding rounds" />
        <select id="admin-round-select" className={input} value={roundId} onChange={(e) => setRoundId(e.target.value)}>
          <option value="">Pick a round</option>
          {roundList.map((r) => (
            <option key={r.id} value={r.id}>
              {r.id} · {r.title} · {r.status}
            </option>
          ))}
        </select>
        {!rounds.loading && !roundList.length && !rounds.error ? <p className="mt-1 text-sm text-grey-mid">No funding rounds yet.</p> : null}

        {selected ? (
          <div className="mt-4 space-y-4">
            <p className="text-sm text-grey-mid">
              Raised ${Number(selected.raised_amount).toLocaleString("en-US")} of ${Number(selected.target_amount).toLocaleString("en-US")} ·
              status {selected.status} · deadline {show(selected.deadline)}
            </p>
            <LoadError error={impact.error} what="this round's tranches" />
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                className={btn}
                disabled={!next}
                onClick={() =>
                  requestWrite({
                    panel: "funding",
                    action: `Disburse tranche ${next}`,
                    target: roundLabel,
                    run: () => adminApi.disburse(roundId, next),
                  })
                }
              >
                {next ? `Disburse tranche ${next}` : impact.loading ? "Checking tranches…" : impact.error ? "Tranches unknown" : "All tranches released"}
              </button>
              <button
                type="button"
                className={btn}
                onClick={() =>
                  requestWrite({
                    panel: "funding",
                    action: "Open round on chain (initialize_round)",
                    target: roundLabel,
                    run: () => adminApi.initRoundOnChain(roundId),
                  })
                }
              >
                Open on chain
              </button>
            </div>

            <form onSubmit={submitReport} noValidate className="grid gap-2 md:grid-cols-3" aria-label="File progress report">
              <div>
                <label htmlFor="report-url" className={label}>
                  Report URL
                </label>
                <input
                  id="report-url"
                  className={input}
                  value={report.report_url}
                  maxLength={500}
                  onChange={(e) => setReport((r) => ({ ...r, report_url: e.target.value }))}
                />
              </div>
              <div>
                <label htmlFor="report-hash" className={label}>
                  or report hash
                </label>
                <input
                  id="report-hash"
                  className={input}
                  value={report.report_hash}
                  maxLength={64}
                  onChange={(e) => setReport((r) => ({ ...r, report_hash: e.target.value }))}
                />
              </div>
              <div className="flex items-end">
                <button type="submit" className={btn}>
                  File progress report
                </button>
              </div>
              {reportError ? (
                <p role="alert" className="text-xs text-red-300 md:col-span-3">
                  {reportError}
                </p>
              ) : null}
            </form>

            <form onSubmit={submitScores} noValidate className="grid gap-2 md:grid-cols-3" aria-label="Record impact">
              <div>
                <label htmlFor="pre-score" className={label}>
                  Before score (0-100)
                </label>
                <input
                  id="pre-score"
                  type="number"
                  min="0"
                  max="100"
                  step="1"
                  className={input}
                  value={scores.pre_score}
                  onChange={(e) => setScores((s) => ({ ...s, pre_score: e.target.value }))}
                />
              </div>
              <div>
                <label htmlFor="post-score" className={label}>
                  After score (0-100)
                </label>
                <input
                  id="post-score"
                  type="number"
                  min="0"
                  max="100"
                  step="1"
                  className={input}
                  value={scores.post_score}
                  onChange={(e) => setScores((s) => ({ ...s, post_score: e.target.value }))}
                />
              </div>
              <div className="flex items-end">
                <button type="submit" className={btn}>
                  Record impact
                </button>
              </div>
              {scoreError ? (
                <p role="alert" className="text-xs text-red-300 md:col-span-3">
                  {scoreError}
                </p>
              ) : null}
            </form>
          </div>
        ) : null}
      </div>
      <ResultView entry={result} />
    </Panel>
  );
}

// ── Alerts ───────────────────────────────────────────────────────────────────
export function AlertsPanel({ requestWrite, result, refreshKey, onAuthError }) {
  const alerts = useLoad(
    () =>
      adminApi.listAlerts().catch((err) => {
        if (err?.status === 403) onAuthError?.();
        throw err;
      }),
    [refreshKey]
  );
  const subs = alerts.data?.subscriptions || [];
  const events = alerts.data?.events || [];
  return (
    <Panel title="Alerts" description="Subscriptions as the server stores them (targets masked). Webhooks are turned on with a signed test POST.">
      <LoadError error={alerts.error} what="alert subscriptions" />
      {alerts.data ? (
        <>
          <p className="text-xs text-grey-mid">
            Sending {alerts.data.send_enabled ? "on" : "off"} · email {alerts.data.email_configured ? "configured" : "not configured"} · webhook
            secret {alerts.data.webhook_secret_set ? "set" : "not set"} · {events.length} recent events
          </p>
          <div className="mt-2 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs uppercase text-grey-mid">
                <tr>
                  <th className="py-1 pr-3">Region</th>
                  <th className="py-1 pr-3">Channel</th>
                  <th className="py-1 pr-3">Target</th>
                  <th className="py-1 pr-3">Threshold</th>
                  <th className="py-1 pr-3">State</th>
                  <th className="py-1 pr-3" />
                </tr>
              </thead>
              <tbody>
                {subs.map((s) => (
                  <tr key={s.id} data-testid="admin-sub-row" className="border-t border-grey-dark/40">
                    <td className="py-1 pr-3">{show(s.region_id)}</td>
                    <td className="py-1 pr-3">{s.channel}</td>
                    <td className="py-1 pr-3 font-mono text-xs">{s.target}</td>
                    <td className="py-1 pr-3">{show(s.threshold)}</td>
                    <td className="py-1 pr-3">
                      {s.active ? "active" : "inactive"}
                      {s.verified ? ", verified" : ""}
                    </td>
                    <td className="py-1 pr-3">
                      {s.channel === "webhook" && !s.active ? (
                        <button
                          type="button"
                          className={btn}
                          onClick={() =>
                            requestWrite({
                              panel: "alerts",
                              action: "Activate webhook (signed test POST)",
                              target: `${s.id} · ${s.target}`,
                              run: () => adminApi.activateWebhook(s.id),
                            })
                          }
                        >
                          Activate
                        </button>
                      ) : null}
                    </td>
                  </tr>
                ))}
                {!subs.length ? (
                  <tr>
                    <td colSpan={6} className="py-2 text-grey-mid">
                      No subscriptions yet.
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        </>
      ) : null}
      <ResultView entry={result} />
    </Panel>
  );
}

// ── Solana status ────────────────────────────────────────────────────────────
export function SolanaPanel({ refreshKey }) {
  const st = useLoad(() => adminApi.getSolanaStatus(), [refreshKey]);
  const d = st.data;
  return (
    <Panel title="Solana status" description="The server signer on devnet and how ledger records are written.">
      <LoadError error={st.error} what="Solana status" />
      {d ? (
        <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm" data-testid="admin-solana">
          <dt className="text-grey-mid">Signer ready</dt>
          <dd>{d.ready ? "yes" : "no"}</dd>
          <dt className="text-grey-mid">Signer</dt>
          <dd className="break-all font-mono text-xs">{show(d.pubkey)}</dd>
          <dt className="text-grey-mid">Signer source</dt>
          <dd>{show(d.signer_source)}</dd>
          <dt className="text-grey-mid">Balance (devnet SOL)</dt>
          <dd>{show(d.balance_sol)}</dd>
          <dt className="text-grey-mid">Ledger mode</dt>
          <dd>{show(d.ledger_mode)}</dd>
          <dt className="text-grey-mid">Program id</dt>
          <dd className="break-all font-mono text-xs">{show(d.program_id)}</dd>
          <dt className="text-grey-mid">Solana SDK</dt>
          <dd>{d.sdk_available ? "installed" : "not installed"}</dd>
          {d.fund_command ? (
            <>
              <dt className="text-grey-mid">Fund on devnet</dt>
              <dd className="font-mono text-xs">{d.fund_command}</dd>
            </>
          ) : null}
        </dl>
      ) : null}
      <button type="button" className={`${btn} mt-3`} onClick={st.reload}>
        Refresh
      </button>
    </Panel>
  );
}
