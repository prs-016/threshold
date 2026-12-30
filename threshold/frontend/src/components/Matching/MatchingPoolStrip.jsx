import PoolProgress from "./PoolProgress";
import { livePools } from "../../utils/matching";

/**
 * Live matching pools (upcoming, active or cap reached) for a round or region.
 * Renders nothing when there are none, so pages without pools look unchanged.
 */
export default function MatchingPoolStrip({ pools, compact = false, title = "Matching" }) {
  const live = livePools(pools);
  if (!live.length) return null;
  return (
    <div className="space-y-2" data-testid="matching-strip">
      {title && <div className="text-xs uppercase tracking-[0.2em] text-grey-mid">{title}</div>}
      {live.map((pool) => (
        <PoolProgress key={pool.id} pool={pool} compact={compact} />
      ))}
    </div>
  );
}
