import { chartGeometry } from "../../utils/backtest";
import { formatDate } from "../../utils/format";

const MARKER_COLORS = { watch: "#F1C40F", critical: "#C0392B" };

/** Score (teal, left axis) and DHW (orange, right axis) over the backtest window. */
export default function BacktestChart({ caseData }) {
  const g = chartGeometry(caseData);
  if (!g || g.points === 0) {
    return (
      <div className="flex h-32 items-center justify-center rounded border border-grey-dark/60 text-xs text-grey-mid">
        No data for this window
      </div>
    );
  }
  const { width, height, pad } = g;
  const bottom = height - pad.b;
  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={`Score and degree heating weeks from ${formatDate(g.startLabel)} to ${formatDate(g.endLabel)}`}
      className="h-auto w-full"
      data-testid="backtest-chart"
    >
      <rect x={pad.l} y={pad.t} width={width - pad.l - pad.r} height={bottom - pad.t} fill="none" stroke="#2C3E50" />
      {g.levels.map((l) => (
        <g key={l.value}>
          <line x1={pad.l} x2={width - pad.r} y1={l.y} y2={l.y} stroke="#BDC3C7" strokeOpacity="0.35" strokeDasharray="4 4" />
        </g>
      ))}
      {g.scoreTicks.map((t) => (
        <text key={`s${t.value}`} x={pad.l - 6} y={t.y + 3} textAnchor="end" fontSize="10" fill="#14BDAC">
          {t.value}
        </text>
      ))}
      {g.dhwTicks.map((t) => (
        <text key={`d${t.value}`} x={width - pad.r + 6} y={t.y + 3} fontSize="10" fill="#E67E22">
          {t.value}
        </text>
      ))}
      <path d={g.dhwPath} fill="none" stroke="#E67E22" strokeWidth="1.5" data-testid="dhw-line" />
      <path d={g.scorePath} fill="none" stroke="#14BDAC" strokeWidth="2" data-testid="score-line" />
      <line x1={g.onsetX} x2={g.onsetX} y1={pad.t} y2={bottom} stroke="#F4F6F8" strokeWidth="1.5" data-testid="onset-line" />
      <text x={g.onsetX + 4} y={pad.t + 10} fontSize="10" fill="#F4F6F8">
        Onset
      </text>
      {g.markers.map((m) => (
        <circle
          key={m.kind}
          cx={m.cx}
          cy={m.cy}
          r="4.5"
          fill={MARKER_COLORS[m.kind]}
          stroke="#0A1628"
          data-testid={`marker-${m.kind}`}
        >
          <title>{`Score reached ${m.threshold} on ${formatDate(m.date)}`}</title>
        </circle>
      ))}
      <text x={pad.l} y={height - 8} fontSize="10" fill="#BDC3C7">
        {formatDate(g.startLabel)}
      </text>
      <text x={width - pad.r} y={height - 8} fontSize="10" fill="#BDC3C7" textAnchor="end">
        {formatDate(g.endLabel)}
      </text>
    </svg>
  );
}
