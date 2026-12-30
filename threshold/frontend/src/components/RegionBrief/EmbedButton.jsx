import React, { useId, useState } from "react";
import { Code2 } from "lucide-react";

import { EMBED_HEIGHT, EMBED_THEMES, EMBED_WIDTH, buildEmbedSnippet } from "../../utils/embed";

async function copyText(text, textarea) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // fall through to the selection fallback
  }
  try {
    textarea?.select();
    return document.execCommand?.("copy") === true;
  } catch {
    return false;
  }
}

/** "Embed" button for a region brief: shows a copyable <iframe> snippet for NGO sites. */
export default function EmbedButton({ regionId, regionName }) {
  const [open, setOpen] = useState(false);
  const [theme, setTheme] = useState("light");
  const [status, setStatus] = useState("");
  const panelId = useId();
  const textareaRef = React.useRef(null);
  const snippet = buildEmbedSnippet({ regionId, regionName, theme });

  async function onCopy() {
    const ok = await copyText(snippet, textareaRef.current);
    setStatus(ok ? "Copied to clipboard" : "Couldn't copy: select the text and copy it");
  }

  return (
    <div className="mt-3">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => {
          setOpen((v) => !v);
          setStatus("");
        }}
        className="inline-flex items-center gap-1.5 rounded-full border border-teal-light/40 px-3 py-1 text-xs text-teal-light hover:bg-teal/10"
      >
        <Code2 className="h-3.5 w-3.5" aria-hidden="true" />
        Embed
      </button>
      {open && (
        <div id={panelId} className="mt-3 max-w-xl rounded-[16px] border border-grey-dark/70 bg-black/30 p-4" data-testid="embed-panel">
          <p className="text-xs text-grey-mid">
            Paste this on your site to show this region's live score card ({EMBED_WIDTH}×{EMBED_HEIGHT}, resizable).
          </p>
          <fieldset className="mt-2 flex gap-3 text-xs text-grey-light">
            <legend className="sr-only">Widget theme</legend>
            {EMBED_THEMES.map((value) => (
              <label key={value} className="flex items-center gap-1">
                <input type="radio" name={`${panelId}-theme`} value={value} checked={theme === value} onChange={() => setTheme(value)} />
                {value === "light" ? "Light" : "Dark"}
              </label>
            ))}
          </fieldset>
          <label className="mt-2 block text-xs text-grey-mid">
            Embed code
            <textarea
              ref={textareaRef}
              readOnly
              value={snippet}
              rows={4}
              onFocus={(e) => e.target.select()}
              className="mt-1 w-full rounded-[10px] border border-grey-dark/70 bg-navy p-2 font-mono text-[11px] text-grey-light"
              data-testid="embed-snippet"
            />
          </label>
          <div className="mt-2 flex items-center gap-3">
            <button
              type="button"
              onClick={onCopy}
              className="rounded-full bg-teal/30 px-3 py-1 text-xs text-white hover:bg-teal/50"
            >
              Copy code
            </button>
            <span className="text-xs text-grey-mid" role="status" aria-live="polite">
              {status}
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
