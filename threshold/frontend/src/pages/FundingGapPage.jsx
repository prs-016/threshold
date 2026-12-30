import { useApiResource } from "../hooks/useApiResource";
import FundingGapRadar, { normalizeRow } from "../components/FundingGap/FundingGapRadar";
import { formatMoney, isNum } from "../utils/format";

const toRows = (rows) => rows.map(normalizeRow);

export default function FundingGapPage() {
  // Fetch once here and hand the rows to the radar so /funding/gap is not requested twice.
  const { data: gapData, loading, isFallback } = useApiResource({ endpoint: "/api/v1/funding/gap", transform: toRows });
  const rows = Array.isArray(gapData) ? gapData : [];

  const regionCount = rows.length ? rows.length : "—";
  const gaps = rows.map((r) => r.funding_gap).filter(isNum).map(Number);
  const maxGap = gaps.length ? Math.max(...gaps) : null;
  const scored = rows.filter((r) => isNum(r.threshold_score)).length;
  return (
    <div className="w-full h-full bg-navy overflow-auto p-8">
      <div className="max-w-7xl mx-auto">
        <div className="flex justify-between items-end mb-8">
          <div>
            <h1 className="text-3xl font-bold text-white mb-2">The Funding Gap Radar</h1>
            <p className="text-grey-mid max-w-2xl">
              Visualizing the discrepancy between ecological crisis severity and active financial
              intervention. Regions in the top-right quadrant pair high threshold proximity with large
              funding gaps, and need capital first.
            </p>
          </div>
          <div className="flex space-x-4">
            <div className="bg-navy border border-grey-dark px-4 py-2 rounded">
              <div className="text-xs text-grey-mid uppercase tracking-widest">Total Monitored</div>
              <div className="text-xl font-bold text-teal-light">
                {regionCount} {regionCount !== "—" ? "Regions" : ""}
              </div>
              {rows.length > 0 && <div className="text-[10px] text-grey-mid">{scored} with measured data</div>}
            </div>
            <div className="bg-navy border border-red-alert/50 px-4 py-2 rounded shadow-[0_0_10px_rgba(192,57,43,0.2)]">
              <div className="text-xs text-grey-mid uppercase tracking-widest">Max Gap</div>
              <div className="text-xl font-bold text-red-alert">{formatMoney(maxGap)}</div>
            </div>
          </div>
        </div>

        <FundingGapRadar data={rows} loading={loading} source={isFallback ? "Fallback" : "Live API"} />
      </div>
    </div>
  );
}
