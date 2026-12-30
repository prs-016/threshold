import React from 'react';
import { useNavigate } from 'react-router-dom';
import { coverageLabel, formatMoney, formatScore, isNum } from '../../utils/format';

export default function TriageRow({ region }) {
  const navigate = useNavigate();
  const hasScore = isNum(region.current_score);
  const score = hasScore ? Number(region.current_score) : null;
  const hasDays = isNum(region.days_to_threshold);
  const coverage = coverageLabel(region.data_coverage);

  const getThreatColor = (t) => {
    switch (t) {
      case 'thermal': return 'bg-red-alert/20 text-red-alert border-red-alert/50';
      case 'hypoxia': return 'bg-orange/20 text-orange border-orange/50';
      case 'acidification': return 'bg-yellow/20 text-yellow border-yellow/50';
      case 'nutrient': return 'bg-teal/20 text-teal-light border-teal/50';
      default: return 'bg-grey-dark text-white border-grey-mid';
    }
  };

  const getUrgencyColor = (score) => {
    if (score >= 8) return 'bg-red-alert';
    if (score >= 6) return 'bg-orange';
    if (score >= 4) return 'bg-yellow';
    return 'bg-teal';
  };

  return (
    <tr className="hover:bg-grey-dark/20 transition-colors group">
      <td className="p-4 font-medium text-white">
        {region.name}
        {coverage && <div className="mt-0.5 text-[10px] font-normal uppercase tracking-wider text-grey-mid">{coverage}</div>}
      </td>
      <td className="p-4">
        <span className={`px-2 py-1 text-xs rounded border ${getThreatColor(region.threat_type)} uppercase tracking-widest`}>
          {region.threat_type ?? '—'}
        </span>
      </td>
      <td className="p-4">
        {hasDays ? (
          <div className={`text-xl font-mono font-bold ${Number(region.days_to_threshold) < 90 ? 'text-red-alert' : 'text-white'}`}>
            {region.days_to_threshold} <span className="text-sm font-sans tracking-tight text-grey-mid font-normal">DAYS</span>
          </div>
        ) : (
          <div className="font-mono text-xl text-grey-mid" title="No projection without measured data">—</div>
        )}
      </td>
      <td className="p-4 w-48" data-testid="triage-score">
        <div className="flex items-center justify-between mb-1">
          <span className={`text-xs font-mono ${hasScore ? '' : 'text-grey-mid'}`}>
            {hasScore ? `${formatScore(score)}/10` : 'No data'}
          </span>
        </div>
        <div className="w-full bg-grey-dark rounded-full h-1.5 overflow-hidden">
          {hasScore && (
            <div
              className={`h-full ${getUrgencyColor(score)}`}
              style={{ width: `${Math.min(100, (score / 10) * 100)}%` }}
            />
          )}
        </div>
      </td>
      <td className="p-4 text-right">
        <div className={`font-mono text-sm ${isNum(region.funding_gap) ? 'text-red-alert' : 'text-grey-mid'}`}>
          {formatMoney(region.funding_gap)}
        </div>
      </td>
      <td className="p-4 text-center">
        <button 
          onClick={() => navigate(`/region/${region.id}`)}
          className="text-teal-light opacity-0 group-hover:opacity-100 focus:opacity-100 transition duration-300 font-bold uppercase text-xs tracking-wider"
        >
          View Brief →
        </button>
      </td>
    </tr>
  );
}
