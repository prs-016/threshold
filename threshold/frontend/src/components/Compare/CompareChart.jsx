import React, { useMemo, useState } from "react";

import { COMPARE_SERIES, buildChart, nearestValues } from "../../utils/compare";
import { formatDate, formatNumber } from "../../utils/format";

/**
 * Overlaid line chart, one line per region (fixed colour + dash per selection
 * slot). Only measured points are drawn. Hovering shows each region's value on
 * the nearest date. Regions with no measured points are named in the legend.
 *
 * series: [{ id, name, slot, points:[{t,date,value}] }]
 */
export default function CompareChart({ series, metric, width = 720, height = 280 }) {
  const chart = useMemo(() => buildChart(series, { width, height }), [series, width, height]);
  const [hoverT, setHoverT] = useState(null);

  const readout = hoverT == null || !chart ? null : nearestValues(series, hoverT);

  function onMove(event) {
    if (!chart) return;
    const svg = event.currentTarget;
    const rect = svg.getBoundingClientRect();
    if (!rect.width) return;
    const px = ((event.clientX - rect.left) / rect.width) * width;
    const clamped = Math.min(Math.max(px, chart.pad.left), chart.pad.left + chart.innerW);
    setHoverT(chart.tMin + ((clamped - chart.pad.left) / chart.innerW) * (chart.tMax - chart.tMin));
  }

  return (
    <figure className="rounded-[24px] border border-grey-dark/70 bg-black/20 p-4" data-testid="compare-chart">
      <figcaption className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <span className="text-xs uppercase tracking-[0.2em] text-grey-mid">{metric.label} over time</span>
        <ul className="flex flex-wrap gap-4 text-xs text-grey-light" aria-label="Legend" data-testid="compare-legend">
          {series.map((s) => {
            const style = COMPARE_SERIES[s.slot];
            return (
              <li key={s.id} className="flex items-center gap-2">
                <svg width="28" height="10" aria-hidden="true">
                  <line x1="0" y1="5" x2="28" y2="5" stroke={style.color} strokeWidth="2.5" strokeDasharray={style.dash} />
                </svg>
                <span>
                  {s.name}
                  {s.points.length === 0 && <span className="ml-1 text-grey-mid">(No data)</span>}
                </span>
              </li>
            );
          })}
        </ul>
      </figcaption>

      {!chart ? (
        <p className="py-12 text-center text-sm text-grey-mid" data-testid="compare-chart-empty">
          No measured {metric.label.toLowerCase()} history for the selected regions yet.
        </p>
      ) : (
        <div className="relative">
          <svg
            viewBox={`0 0 ${width} ${height}`}
            className="h-auto w-full"
            role="img"
            aria-label={`${metric.label} for ${series.map((s) => s.name).join(", ")}. Use the table view for exact values.`}
            onMouseMove={onMove}
            onMouseLeave={() => setHoverT(null)}
          >
            {chart.yTicks.map((tick) => (
              <g key={tick.value}>
                <line x1={chart.pad.left} x2={width - chart.pad.right} y1={tick.y} y2={tick.y} stroke="#2C3E50" strokeWidth="1" />
                <text x={chart.pad.left - 6} y={tick.y + 3} textAnchor="end" fontSize="10" fill="#95A5A6">
                  {formatNumber(tick.value, metric.digits)}
                </text>
              </g>
            ))}
            {chart.xTicks.map((tick, i) => (
              <text
                key={tick.t}
                x={tick.x}
                y={height - 10}
                textAnchor={i === 0 ? "start" : i === chart.xTicks.length - 1 ? "end" : "middle"}
                fontSize="10"
                fill="#95A5A6"
              >
                {formatDate(new Date(tick.t).toISOString().slice(0, 10))}
              </text>
            ))}
            {chart.lines.map((line) => {
              const s = series.find((item) => item.id === line.id);
              const style = COMPARE_SERIES[s.slot];
              if (!line.count) return null;
              return (
                <g key={line.id} data-testid={`compare-line-${line.id}`}>
                  {line.count > 1 && (
                    <path d={line.path} fill="none" stroke={style.color} strokeWidth="2" strokeDasharray={style.dash} strokeLinejoin="round" />
                  )}
                  {line.last && (
                    <circle cx={line.last.cx} cy={line.last.cy} r="4" fill={style.color} stroke="#0A1628" strokeWidth="2" />
                  )}
                </g>
              );
            })}
            {hoverT != null && (
              <line x1={chart.x(hoverT)} x2={chart.x(hoverT)} y1={chart.pad.top} y2={chart.pad.top + chart.innerH} stroke="#95A5A6" strokeWidth="1" />
            )}
          </svg>
          {readout && (
            <div
              className="pointer-events-none absolute right-2 top-2 rounded-[12px] border border-grey-dark/70 bg-navy/95 px-3 py-2 text-xs text-grey-light"
              data-testid="compare-tooltip"
            >
              {readout.map(({ id, point }) => {
                const s = series.find((item) => item.id === id);
                return (
                  <div key={id} className="flex items-center gap-2">
                    <span className="inline-block h-2 w-2 rounded-full" style={{ background: COMPARE_SERIES[s.slot].color }} />
                    <span>{s.name}:</span>
                    <span className="font-mono text-white">
                      {point ? `${formatNumber(point.value, metric.digits, { suffix: metric.unit })} (${formatDate(point.date)})` : "No data"}
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </figure>
  );
}
