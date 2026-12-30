import { useState } from "react";
import { CheckCircle2, ChevronDown, ChevronUp, PenLine } from "lucide-react";

import { api } from "../../utils/api";
import { formatDate, formatMoney } from "../../utils/format";
import { buildVoteMessage, shortKey, signText } from "../../utils/solanaWallet";

const STATUS_STYLE = {
  open: "border-teal-light/40 bg-teal/15 text-teal-light",
  upcoming: "border-orange/40 bg-orange/10 text-orange",
  closed: "border-grey-mid/40 bg-white/5 text-grey-mid",
};

function usd(value) {
  return formatMoney(value, { empty: "$0" });
}

function OptionBar({ option, selectable, checked, onSelect, name }) {
  const pct = option.share == null ? null : Math.round(option.share * 1000) / 10;
  return (
    <li className="rounded-2xl border border-grey-dark/70 bg-white/[0.02] p-3" data-testid="proposal-option">
      <div className="flex items-center justify-between gap-3 text-sm">
        <label className="flex items-center gap-2 text-white">
          {selectable && (
            <input
              type="radio"
              name={name}
              value={option.id}
              checked={checked}
              onChange={() => onSelect(option.id)}
              className="accent-teal-light"
            />
          )}
          <span>{option.label}</span>
        </label>
        <span className="font-mono text-xs text-grey-mid" data-testid="option-total">
          {pct == null ? "—" : `${pct}%`} · {usd(option.weighted_total)}
        </span>
      </div>
      <div className="mt-2 h-2 overflow-hidden rounded-full bg-grey-dark/60" aria-hidden="true">
        <div className="h-full rounded-full bg-teal-light" style={{ width: `${pct ?? 0}%` }} />
      </div>
      <div className="mt-1 text-[11px] text-grey-mid">
        {option.weighted_votes} weighted vote{option.weighted_votes === 1 ? "" : "s"}
        {option.zero_weight_votes > 0 && ` · ${option.zero_weight_votes} with no verified donation`}
      </div>
    </li>
  );
}

function VoteList({ results }) {
  const labels = Object.fromEntries(results.options.map((o) => [o.id, o.label]));
  if (results.votes.length === 0) {
    return <p className="text-xs text-grey-mid">No votes yet.</p>;
  }
  return (
    <table className="w-full text-left text-xs" data-testid="vote-list">
      <thead className="text-grey-mid">
        <tr>
          <th className="py-1 pr-2 font-medium">Wallet</th>
          <th className="py-1 pr-2 font-medium">Choice</th>
          <th className="py-1 pr-2 font-medium">Weight</th>
          <th className="py-1 font-medium">Voted</th>
        </tr>
      </thead>
      <tbody>
        {results.votes.map((v) => (
          <tr key={v.wallet} className="border-t border-grey-dark/50 text-white" data-testid="vote-row">
            <td className="py-1 pr-2 font-mono" title={v.wallet}>
              {shortKey(v.wallet)}
            </td>
            <td className="py-1 pr-2">{labels[v.option_id] || v.option_id}</td>
            <td className="py-1 pr-2 font-mono">{v.weight > 0 ? usd(v.weight) : "0 (no donation)"}</td>
            <td className="py-1 text-grey-mid">{formatDate(v.voted_at, { withTime: true })}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/**
 * One proposal: weighted result bars, and (while open, with a wallet connected)
 * a choice plus "Sign and vote", which signs the canonical message with
 * signMessage and posts it. Nothing is sent on chain.
 */
export default function ProposalCard({ proposal, wallet, provider, onVoted }) {
  const [choice, setChoice] = useState(null);
  const [phase, setPhase] = useState("idle"); // idle | signing | done
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);
  const [votes, setVotes] = useState(null);
  const [votesOpen, setVotesOpen] = useState(false);
  const [votesError, setVotesError] = useState(null);

  const open = proposal.status === "open";
  const canVote = open && Boolean(wallet && provider);

  const submit = async () => {
    if (!choice) return;
    setError(null);
    setPhase("signing");
    try {
      const { nonce, issued } = await api.getVoteNonce();
      const message = buildVoteMessage({ proposalId: proposal.id, optionId: choice, nonce, issued });
      const signature = await signText(provider, message);
      const accepted = await api.castVote(proposal.id, { wallet, option_id: choice, nonce, issued, signature });
      setResult(accepted);
      setPhase("done");
      setVotes(null);
      onVoted?.();
    } catch (err) {
      setPhase("idle");
      setError(err?.message || "The vote did not go through");
    }
  };

  const toggleVotes = async () => {
    const next = !votesOpen;
    setVotesOpen(next);
    if (next && !votes) {
      setVotesError(null);
      try {
        setVotes(await api.getProposalResults(proposal.id));
      } catch (err) {
        setVotesError(err?.message || "Couldn't load the votes");
      }
    }
  };

  return (
    <article className="rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-6" data-testid="proposal-card">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <h2 className="text-lg font-semibold text-white">{proposal.question}</h2>
        <span
          className={`rounded-full border px-3 py-0.5 text-[11px] font-bold uppercase tracking-wider ${STATUS_STYLE[proposal.status] || STATUS_STYLE.closed}`}
          data-testid="proposal-status"
        >
          {proposal.status}
        </span>
      </div>
      {proposal.description && <p className="mt-2 text-sm text-grey-mid">{proposal.description}</p>}
      <p className="mt-2 text-xs text-grey-mid">
        {proposal.status === "upcoming" ? "Opens " : "Opened "}
        {formatDate(proposal.opens_at, { withTime: true })} · {proposal.status === "closed" ? "Closed " : "Closes "}
        {formatDate(proposal.closes_at, { withTime: true })}
      </p>

      <ul className="mt-4 flex flex-col gap-2">
        {proposal.options.map((option) => (
          <OptionBar
            key={option.id}
            option={option}
            name={`vote-${proposal.id}`}
            selectable={canVote && phase !== "signing"}
            checked={choice === option.id}
            onSelect={setChoice}
          />
        ))}
      </ul>

      <p className="mt-3 text-xs text-grey-mid" data-testid="proposal-totals">
        {proposal.total_weight > 0
          ? `${usd(proposal.total_weight)} of verified donations voted`
          : "No weighted votes yet"}
        {` · ${proposal.total_votes} vote${proposal.total_votes === 1 ? "" : "s"}`}
        {proposal.zero_weight_votes > 0 && ` (${proposal.zero_weight_votes} from wallets with no verified donation, weight 0)`}
      </p>

      {canVote && (
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={submit}
            disabled={!choice || phase === "signing"}
            className="inline-flex items-center gap-2 rounded-full bg-teal px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-teal-light disabled:cursor-not-allowed disabled:opacity-50"
          >
            <PenLine className="h-4 w-4" aria-hidden="true" />
            {phase === "signing" ? "Waiting for your wallet…" : "Sign and vote"}
          </button>
          <span className="text-[11px] text-grey-mid">Your wallet signs a message only. Nothing is sent and no fee is paid.</span>
        </div>
      )}
      {open && !wallet && <p className="mt-4 text-xs text-grey-mid">Connect a wallet above to vote.</p>}
      {result && (
        <p className="mt-3 flex items-center gap-2 text-sm text-teal-light" role="status" data-testid="vote-accepted">
          <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
          {result.message} for {shortKey(result.wallet)} with weight{" "}
          {result.weight > 0 ? usd(result.weight) : "0 (no verified donation from this wallet)"}.
        </p>
      )}
      {error && (
        <p className="mt-3 text-sm text-orange" role="alert" data-testid="vote-error">
          {error}
        </p>
      )}

      <button
        type="button"
        onClick={toggleVotes}
        className="mt-4 inline-flex items-center gap-1 text-xs text-teal-light hover:text-white"
        aria-expanded={votesOpen}
      >
        {votesOpen ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
        {votesOpen ? "Hide votes" : "Show every vote"}
      </button>
      {votesOpen && (
        <div className="mt-2">
          {votesError && <p className="text-xs text-orange">{votesError}</p>}
          {!votesError && !votes && <p className="text-xs text-grey-mid">Loading votes…</p>}
          {votes && <VoteList results={votes} />}
        </div>
      )}
    </article>
  );
}
