import { Layers } from "lucide-react";
import React, { useId, useState } from "react";

import { coordinates, featureTitle, layerStyle } from "../../utils/mapLayers";
import { severityHue } from "./WarRoomGlobe";
import HistorySlider from "./HistorySlider";

function Swatch({ color }) {
  return <span aria-hidden="true" className="inline-block h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: color }} />;
}

/** Legend for the region rings: the score scale and the grey "No data" ring. */
export function ScoreLegend() {
  const stops = [0, 2.5, 5, 7.5, 10].map((s) => `hsl(${severityHue(s)}, 100%, 50%)`).join(", ");
  return (
    <div className="mt-3" data-testid="score-legend">
      <p className="text-[10px] uppercase tracking-[0.2em] text-grey-mid">Region rings: threshold score</p>
      <div aria-hidden="true" className="mt-1 h-2 rounded-full" style={{ background: `linear-gradient(to right, ${stops})` }} />
      <div className="mt-0.5 flex justify-between font-mono text-[10px] text-grey-mid">
        <span>0</span><span>5</span><span>10</span>
      </div>
      <p className="mt-1 flex items-center gap-1.5 text-[11px] text-grey-mid">
        <Swatch color="rgba(170, 178, 189, 0.85)" /> Grey ring: no data
      </p>
    </div>
  );
}

function LayerItems({ layer, onSelect }) {
  if (!layer.features.length) return <p className="mt-1 text-[11px] text-grey-mid">No data</p>;
  return (
    <details className="mt-1">
      <summary className="cursor-pointer text-[11px] text-teal-light">List {layer.features.length} item{layer.features.length === 1 ? "" : "s"}</summary>
      <ul className="mt-1 max-h-40 space-y-0.5 overflow-y-auto pr-1">
        {layer.features.map((f) => (
          <li key={f.id ?? featureTitle(f)}>
            <button
              type="button"
              onClick={() => onSelect(f)}
              className="w-full rounded px-1.5 py-0.5 text-left text-[11px] text-white hover:bg-white/10 focus:bg-white/10"
            >
              {featureTitle(f)}
              {!coordinates(f) && <span className="text-grey-mid"> · not on the globe (no position)</span>}
            </button>
          </li>
        ))}
      </ul>
    </details>
  );
}

/**
 * Layer switches, legend, item lists (the keyboard and screen reader way to
 * open any item's details) and the score-history slider.
 */
export default function MapLayerPanel({ status, layers, skipped, visible, onToggle, onSelect, history, historyDay, onHistoryDay }) {
  const [open, setOpen] = useState(true);
  const bodyId = useId();
  return (
    <section aria-label="Map layers" className="pointer-events-auto rounded-xl border border-grey-dark/60 bg-black/60 text-sm backdrop-blur-md" data-testid="map-layer-panel">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={bodyId}
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center gap-2 px-4 py-2.5 text-left font-mono text-[10px] uppercase tracking-[0.25em] text-teal-light"
      >
        <Layers className="h-3 w-3" aria-hidden="true" />
        Map layers
        <span aria-hidden="true" className="ml-auto">{open ? "−" : "+"}</span>
      </button>
      <div id={bodyId} hidden={!open} className="max-h-[50vh] overflow-y-auto px-4 pb-4">
        <p role="status" className="text-[11px] text-grey-mid">
          {status === "loading" && "Loading map layers…"}
          {status === "error" && "No data: the map layers could not be loaded. Region rings still show when the region list loads."}
          {status === "ok" && layers.length === 0 && "No data"}
        </p>
        {status === "ok" && layers.length > 0 && (
          <fieldset>
            <legend className="sr-only">Show or hide layers</legend>
            <ul className="space-y-2">
              {layers.map((layer) => {
                const style = layerStyle(layer.id);
                const inputId = `${bodyId}-${layer.id}`;
                return (
                  <li key={layer.id}>
                    <div className="flex items-start gap-2">
                      <input
                        id={inputId}
                        type="checkbox"
                        checked={visible[layer.id] !== false}
                        onChange={(e) => onToggle(layer.id, e.target.checked)}
                        className="mt-0.5 accent-teal-light"
                        aria-describedby={`${inputId}-desc`}
                      />
                      <label htmlFor={inputId} className="flex flex-1 items-center gap-1.5 text-white">
                        <Swatch color={style.color} />
                        <span>{layer.title}</span>
                        <span className="ml-auto font-mono text-[11px] text-grey-mid">{layer.count ?? layer.features.length}</span>
                      </label>
                    </div>
                    <p id={`${inputId}-desc`} className="ml-5 text-[11px] text-grey-mid">
                      {style.legend}. {layer.description}
                      {layer.unplaced > 0 && ` ${layer.unplaced} without a stored position.`}
                      {layer.error && ` ${layer.error}.`}
                    </p>
                    <div className="ml-5">
                      <LayerItems layer={layer} onSelect={onSelect} />
                    </div>
                  </li>
                );
              })}
            </ul>
          </fieldset>
        )}
        {status === "ok" && skipped.length > 0 && (
          <p className="mt-2 text-[11px] text-grey-mid">
            Not installed yet: {skipped.map((s) => s.title || s.id).join(", ")}.
          </p>
        )}
        <ScoreLegend />
        {history && <HistorySlider history={history} day={historyDay} onDay={onHistoryDay} />}
      </div>
    </section>
  );
}
