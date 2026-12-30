import React, { useEffect, useId, useState } from "react";
import { Bell, ShieldCheck, X } from "lucide-react";

import { api } from "../../utils/api";

const DEFAULT_THRESHOLD = "7";

const SUCCESS_HEADINGS = {
  pending_verification: "Check your inbox",
  active: "Alert is on",
  stored_inactive: "Webhook saved",
};

/**
 * "Get alerts" button plus a small form: tell me when this region (or any
 * region, regionId="all") reaches a threshold proximity score.
 * The server decides which channels it offers (GET /alerts/status).
 */
export default function AlertSignup({ regionId = "all", regionName, className = "", compact = false }) {
  const [open, setOpen] = useState(false);
  const label = regionId === "all" ? "any monitored region" : regionName || regionId;

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className={`inline-flex items-center gap-2 rounded-full border border-teal-light/40 text-teal-light transition hover:bg-teal/10 ${
          compact ? "px-3 py-1 text-sm" : "px-4 py-2 text-sm"
        } ${className}`}
        aria-haspopup="dialog"
      >
        <Bell className="h-4 w-4" aria-hidden="true" />
        Get alerts
      </button>
      {open && <AlertDialog regionId={regionId} label={label} onClose={() => setOpen(false)} />}
    </>
  );
}

export function AlertDialog({ regionId, label, onClose }) {
  const ids = useId();
  const [status, setStatus] = useState(null); // GET /alerts/status, null until loaded or on error
  const [channel, setChannel] = useState("webhook");
  const [target, setTarget] = useState("");
  const [threshold, setThreshold] = useState(DEFAULT_THRESHOLD);
  const [weeklyBrief, setWeeklyBrief] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);

  useEffect(() => {
    let alive = true;
    api
      .getAlertsStatus()
      .then((s) => alive && setStatus(s))
      .catch(() => alive && setStatus(null));
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const emailOff = status?.email_enabled === false;
  // Weekly brief email: offered only when the server has it switched on (off by default).
  const briefOffered = channel === "email" && status?.weekly_brief_email_enabled === true;

  async function submit(e) {
    e.preventDefault();
    setError(null);
    const value = Number(threshold);
    if (!Number.isFinite(value) || value <= 0 || value > 10) {
      setError("Pick a score above 0 and at most 10.");
      return;
    }
    if (!target.trim()) {
      setError(channel === "email" ? "Enter your email address." : "Enter your webhook URL.");
      return;
    }
    if (channel === "webhook" && !/^https:\/\//i.test(target.trim())) {
      setError("Webhook URLs must start with https://.");
      return;
    }
    setSubmitting(true);
    try {
      const payload = { region_id: regionId, channel, target: target.trim(), threshold: value };
      if (briefOffered && weeklyBrief) payload.weekly_brief = true;
      const res = await api.subscribeAlerts(payload);
      setResult(res);
    } catch (err) {
      if (err?.status === 409 && channel === "email") {
        setError("Email alerts aren't set up on this server yet. Use a webhook instead.");
      } else if (err?.status === 429) {
        setError("Too many sign-ups from your network. Try again later.");
      } else {
        setError(err?.detail || "Couldn't save the alert. Check the details and try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${ids}-title`}
        className="relative w-full max-w-md rounded-[24px] border border-grey-dark/80 bg-navy p-6 text-left text-white shadow-2xl"
        data-testid="alert-dialog"
      >
        <button type="button" onClick={onClose} className="absolute right-4 top-4 rounded-full p-1 hover:bg-white/10" aria-label="Close">
          <X className="h-5 w-5 text-grey-mid" aria-hidden="true" />
        </button>
        <h3 id={`${ids}-title`} className="pr-8 text-xl font-semibold">
          Get alerts
        </h3>
        <p className="mt-1 text-sm text-grey-mid">
          We&apos;ll tell you when {label} reaches your threshold proximity score.
        </p>

        {result ? (
          <div className="mt-5" role="status" data-testid="alert-success">
            <div className="flex items-center gap-2 text-teal-light">
              <ShieldCheck className="h-5 w-5" aria-hidden="true" />
              <span className="font-semibold">{SUCCESS_HEADINGS[result.status] ?? "Saved"}</span>
            </div>
            <p className="mt-2 text-sm text-grey-light">{result.message}</p>
            {result.unsubscribe_url && (
              <p className="mt-3 break-all text-xs text-grey-mid">
                To stop this alert later, open: <span className="font-mono">{result.unsubscribe_url}</span>
              </p>
            )}
            <button
              type="button"
              onClick={onClose}
              className="mt-5 rounded-full border border-teal-light/40 px-4 py-2 text-sm text-teal-light hover:bg-teal/10"
            >
              Done
            </button>
          </div>
        ) : (
          <form className="mt-5 space-y-4" onSubmit={submit} noValidate>
            <fieldset>
              <legend className="text-xs uppercase tracking-[0.2em] text-grey-mid">Send alerts to</legend>
              <div className="mt-2 flex gap-4 text-sm">
                <label className="flex items-center gap-2">
                  <input
                    type="radio"
                    name={`${ids}-channel`}
                    value="webhook"
                    checked={channel === "webhook"}
                    onChange={() => setChannel("webhook")}
                  />
                  Webhook
                </label>
                <label className={`flex items-center gap-2 ${emailOff ? "opacity-50" : ""}`}>
                  <input
                    type="radio"
                    name={`${ids}-channel`}
                    value="email"
                    checked={channel === "email"}
                    disabled={emailOff}
                    onChange={() => setChannel("email")}
                  />
                  Email
                </label>
              </div>
              {emailOff && (
                <p className="mt-1 text-xs text-grey-mid" data-testid="email-off">
                  Email alerts aren&apos;t set up on this server yet.
                </p>
              )}
            </fieldset>

            <div>
              <label htmlFor={`${ids}-target`} className="text-xs uppercase tracking-[0.2em] text-grey-mid">
                {channel === "email" ? "Email address" : "Webhook URL (https)"}
              </label>
              <input
                id={`${ids}-target`}
                type={channel === "email" ? "email" : "url"}
                value={target}
                onChange={(e) => setTarget(e.target.value)}
                placeholder={channel === "email" ? "you@example.org" : "https://hooks.example.org/threshold"}
                autoComplete={channel === "email" ? "email" : "off"}
                className="mt-1 w-full rounded-xl border border-grey-dark bg-black/30 px-3 py-2 text-sm text-white outline-none focus:border-teal-light"
              />
            </div>

            <div>
              <label htmlFor={`${ids}-threshold`} className="text-xs uppercase tracking-[0.2em] text-grey-mid">
                Alert when the score reaches (0–10)
              </label>
              <input
                id={`${ids}-threshold`}
                type="number"
                min="0.1"
                max="10"
                step="0.1"
                value={threshold}
                onChange={(e) => setThreshold(e.target.value)}
                className="mt-1 w-28 rounded-xl border border-grey-dark bg-black/30 px-3 py-2 font-mono text-sm text-white outline-none focus:border-teal-light"
              />
              <p className="mt-1 text-xs text-grey-mid">7 is where a region enters the critical window.</p>
            </div>

            {briefOffered && (
              <label className="flex items-start gap-2 text-sm text-grey-light">
                <input
                  type="checkbox"
                  checked={weeklyBrief}
                  onChange={(e) => setWeeklyBrief(e.target.checked)}
                  className="mt-1"
                />
                <span>
                  Also email me the weekly brief
                  <span className="block text-xs text-grey-mid">Once a week, with a link to stop it in every email.</span>
                </span>
              </label>
            )}

            {error && (
              <p role="alert" className="text-sm text-red-300" data-testid="alert-error">
                {error}
              </p>
            )}

            <p className="text-xs leading-relaxed text-grey-mid" data-testid="alert-privacy">
              We store only what you enter; unsubscribe link in every alert.
              {channel === "email" && " You'll get one confirmation email first; nothing else is sent until you confirm."}
            </p>

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-full bg-teal px-4 py-2 text-sm font-semibold text-white transition hover:bg-teal-light disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? "Saving…" : "Save alert"}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
