import { HeartHandshake } from "lucide-react";

import { matchSentence, quoteMatch } from "../../utils/matching";

/**
 * Donate modal line: "Your $10 becomes $20 with <sponsor>'s match." Matches apply to
 * Solana Pay (devnet USDC) donations only, so with another method it says so instead.
 */
export default function MatchQuote({ pools, amount, method }) {
  const sentence = matchSentence(pools, amount);
  if (!sentence) return null;
  const solana = method === "solana";
  const sponsors = quoteMatch(pools, amount).lines.map((l) => l.pool.sponsor_name);
  return (
    <div
      className={`mb-6 flex items-start gap-3 rounded-2xl border p-4 text-xs leading-relaxed ${
        solana ? "border-teal-light/40 bg-teal/15 text-white" : "border-white/10 bg-white/5 text-grey-light"
      }`}
      data-testid="match-quote"
      role="status"
    >
      <HeartHandshake size={16} className="mt-0.5 shrink-0 text-teal-light" aria-hidden="true" />
      {solana ? (
        <p>
          <span className="font-semibold">{sentence}</span> The match is the sponsor's pledge, recorded when your devnet
          USDC payment confirms, while the cap lasts.
        </p>
      ) : (
        <p>
          Pay with Solana (devnet USDC) to get {sponsors.length > 1 ? "the sponsors' matches" : `${sponsors[0]}'s match`}:{" "}
          {sentence.replace(/^Your/, "your")}
        </p>
      )}
    </div>
  );
}
