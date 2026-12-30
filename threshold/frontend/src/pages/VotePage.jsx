import { useCallback, useEffect, useState } from "react";
import { Info, Wallet } from "lucide-react";

import ProposalCard from "../components/Vote/ProposalCard";
import { api } from "../utils/api";
import { connectWallet, getInjectedProvider, shortKey } from "../utils/solanaWallet";
import { ErrorState } from "./ImpactPage";

export const NO_WALLET_MESSAGE = "Install Phantom and switch to devnet";

const GROUPS = [
  ["open", "Open"],
  ["upcoming", "Upcoming"],
  ["closed", "Closed"],
];

function WalletBar({ provider, wallet, onConnect, connecting, error }) {
  return (
    <div className="mt-6 flex flex-wrap items-center gap-3 rounded-2xl border border-grey-dark/80 bg-white/[0.03] p-4" data-testid="wallet-bar">
      <Wallet className="h-5 w-5 text-teal-light" aria-hidden="true" />
      {!provider && (
        <p className="text-sm text-white" role="status" data-testid="no-wallet">
          No Solana wallet found in this browser. {NO_WALLET_MESSAGE}, then reload this page.
        </p>
      )}
      {provider && !wallet && (
        <button
          type="button"
          onClick={onConnect}
          disabled={connecting}
          className="rounded-full bg-teal px-4 py-2 text-sm font-semibold text-white hover:bg-teal-light disabled:opacity-50"
        >
          {connecting ? "Connecting…" : "Connect wallet"}
        </button>
      )}
      {wallet && (
        <p className="text-sm text-white" data-testid="wallet-connected">
          Connected: <span className="font-mono" title={wallet}>{shortKey(wallet)}</span>
        </p>
      )}
      {error && (
        <p className="w-full text-sm text-orange" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

export default function VotePage() {
  const [provider] = useState(() => getInjectedProvider());
  const [wallet, setWallet] = useState(null);
  const [connecting, setConnecting] = useState(false);
  const [walletError, setWalletError] = useState(null);
  const [proposals, setProposals] = useState([]);
  const [status, setStatus] = useState("loading");

  const load = useCallback(async () => {
    try {
      const rows = await api.getProposals();
      setProposals(Array.isArray(rows) ? rows : []);
      setStatus("ready");
    } catch {
      setStatus("error");
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const connect = async () => {
    setWalletError(null);
    setConnecting(true);
    try {
      setWallet(await connectWallet(provider));
    } catch (err) {
      setWalletError(err?.message || "The wallet did not connect");
    } finally {
      setConnecting(false);
    }
  };

  const weightRule = proposals[0]?.weight_rule;
  const requireDonation = proposals[0]?.require_donation;

  return (
    <div className="mx-auto w-full max-w-5xl p-6 md:p-8">
      <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">Threshold Fund</div>
      <h1 className="mt-2 text-3xl font-bold text-white">Donor votes</h1>
      <p className="mt-3 max-w-3xl text-sm text-grey-mid">
        Donors help set priorities, such as where the next matching round goes. You vote by signing a short message with
        your Solana wallet. Each vote counts by the devnet USDC that wallet gave through Solana Pay, as confirmed on chain.
        Every vote, its wallet and its weight are public; no email or name is collected.
      </p>
      <div className="mt-3 flex items-start gap-2 rounded-2xl border border-orange/30 bg-orange/10 p-3 text-xs text-white">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-orange" aria-hidden="true" />
        <p>
          Devnet donors only. Signing costs nothing and sends nothing.
          {weightRule && <span className="block pt-1 text-grey-mid" data-testid="weight-rule">{weightRule}</span>}
          {requireDonation && (
            <span className="block pt-1 text-grey-mid">This server only accepts votes from wallets with a verified donation.</span>
          )}
        </p>
      </div>

      <WalletBar provider={provider} wallet={wallet} onConnect={connect} connecting={connecting} error={walletError} />

      <div className="mt-6 flex flex-col gap-6">
        {status === "loading" && (
          <div className="p-8 text-center text-sm text-grey-mid" role="status">
            Loading proposals…
          </div>
        )}
        {status === "error" && <ErrorState message="Couldn't load the proposals." onRetry={load} testId="vote-load-error" />}
        {status === "ready" && proposals.length === 0 && (
          <div
            className="rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-8 text-center text-sm text-grey-mid"
            data-testid="vote-empty"
          >
            No proposals yet. They appear here when the fund opens a vote.
          </div>
        )}
        {status === "ready" &&
          GROUPS.map(([key, title]) => {
            const items = proposals.filter((p) => p.status === key);
            if (items.length === 0) return null;
            return (
              <section key={key} aria-label={`${title} proposals`} className="flex flex-col gap-4">
                <h2 className="text-xs font-bold uppercase tracking-[0.2em] text-grey-mid">{title}</h2>
                {items.map((proposal) => (
                  <ProposalCard key={proposal.id} proposal={proposal} wallet={wallet} provider={provider} onVoted={load} />
                ))}
              </section>
            );
          })}
      </div>
    </div>
  );
}
