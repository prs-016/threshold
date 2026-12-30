import { useCallback, useEffect, useState } from "react";

import ConfirmDialog from "../components/Admin/ConfirmDialog";
import NgoPanel from "../components/Admin/NgoPanel";
import { AlertsPanel, FundingPanel, IngestionPanel, RescorePanel, SolanaPanel } from "../components/Admin/AdminPanels";
import { adminApi, clearAdminToken, getAdminToken, setAdminToken } from "../utils/adminApi";

/** Keeps search engines off /admin even where the host sends no X-Robots-Tag header. */
function useNoIndex() {
  useEffect(() => {
    const meta = document.createElement("meta");
    meta.name = "robots";
    meta.content = "noindex, nofollow";
    document.head.appendChild(meta);
    return () => meta.remove();
  }, []);
}

function TokenWarning() {
  return (
    <div role="note" className="rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-sm text-amber-200">
      The admin token gives write access: it can create funding rounds, release tranches, rescore regions and write records to
      Solana devnet. It is kept only in this browser tab (sessionStorage) and is removed when you sign out or close the tab.
    </div>
  );
}

function SignIn({ onSignedIn, notice }) {
  const [token, setToken] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    const candidate = token.trim();
    if (!candidate) {
      setError("Enter the admin token.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await adminApi.whoami(candidate);
      setAdminToken(candidate);
      setToken("");
      onSignedIn();
    } catch (err) {
      setError(err?.status === 403 ? `The server refused this token: ${err.message}` : `Could not check the token: ${err?.message}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="mt-6 max-w-md space-y-3" aria-label="Admin sign in">
      {notice ? (
        <p role="status" className="text-sm text-amber-200">
          {notice}
        </p>
      ) : null}
      <label htmlFor="admin-token" className="block text-xs uppercase tracking-wider text-grey-mid">
        Admin token
      </label>
      <input
        id="admin-token"
        type="password"
        autoComplete="off"
        spellCheck={false}
        value={token}
        onChange={(e) => setToken(e.target.value)}
        className="w-full rounded-md border border-grey-dark bg-navy px-3 py-2 text-sm text-white"
      />
      {error ? (
        <p role="alert" className="text-sm text-red-300">
          {error}
        </p>
      ) : null}
      <button
        type="submit"
        disabled={busy}
        className="rounded-md bg-teal px-4 py-2 text-sm font-semibold text-white hover:bg-teal-light disabled:opacity-50"
      >
        {busy ? "Checking…" : "Sign in"}
      </button>
    </form>
  );
}

export default function AdminPage() {
  useNoIndex();
  const [signedIn, setSignedIn] = useState(() => Boolean(getAdminToken()));
  const [notice, setNotice] = useState(null);
  const [pending, setPending] = useState(null);
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState({});
  const [refreshKey, setRefreshKey] = useState(0);

  const signOut = useCallback((message = null) => {
    clearAdminToken();
    setSignedIn(false);
    setPending(null);
    setResults({});
    setNotice(message);
  }, []);

  const onAuthError = useCallback(
    () => signOut("The server refused the stored token (403). Sign in again."),
    [signOut]
  );

  // A token kept from earlier in this tab is checked again before the panels show.
  useEffect(() => {
    const stored = getAdminToken();
    if (!stored) return;
    adminApi.whoami(stored).catch((err) => {
      if (err?.status === 403) onAuthError();
    });
  }, [onAuthError]);

  const requestWrite = useCallback((write) => setPending(write), []);

  const confirm = async () => {
    if (!pending) return;
    const { panel, action, target, run, onDone } = pending;
    setBusy(true);
    try {
      const result = await run();
      setResults((r) => ({ ...r, [panel]: { action, target, result } }));
      onDone?.(result);
      setRefreshKey((k) => k + 1);
    } catch (err) {
      setResults((r) => ({
        ...r,
        [panel]: { action, target, error: { status: err?.status, message: err?.message || "Request failed" } },
      }));
      if (err?.status === 403) {
        setBusy(false);
        onAuthError();
        return;
      }
    } finally {
      setBusy(false);
    }
    setPending(null);
  };

  return (
    <div className="mx-auto w-full max-w-7xl p-6 md:p-8">
      <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">Operators only</div>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-3xl font-bold text-white">Admin</h1>
        {signedIn ? (
          <button
            type="button"
            onClick={() => signOut()}
            className="rounded-md border border-grey-dark px-4 py-2 text-sm text-grey-mid hover:text-white"
          >
            Sign out
          </button>
        ) : null}
      </div>
      <div className="mt-4">
        <TokenWarning />
      </div>

      {!signedIn ? (
        <SignIn
          notice={notice}
          onSignedIn={() => {
            setNotice(null);
            setSignedIn(true);
          }}
        />
      ) : (
        <div className="mt-6 grid gap-6">
          <IngestionPanel requestWrite={requestWrite} result={results.ingest} refreshKey={refreshKey} />
          <RescorePanel requestWrite={requestWrite} result={results.rescore} />
          <FundingPanel requestWrite={requestWrite} result={results.funding} refreshKey={refreshKey} />
          <AlertsPanel requestWrite={requestWrite} result={results.alerts} refreshKey={refreshKey} onAuthError={onAuthError} />
          <SolanaPanel refreshKey={refreshKey} />
          <NgoPanel requestWrite={requestWrite} result={results.ngos} refreshKey={refreshKey} onAuthError={onAuthError} />
        </div>
      )}

      <ConfirmDialog
        open={Boolean(pending)}
        action={pending?.action}
        target={pending?.target}
        detail={pending?.detail}
        busy={busy}
        onConfirm={confirm}
        onCancel={() => setPending(null)}
      />
    </div>
  );
}
