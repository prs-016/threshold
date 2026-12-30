// WCAG 2.x contrast helpers, used by the colour-contrast tests.

function channels(hex) {
  const h = hex.replace("#", "");
  const full = h.length === 3 ? h.split("").map((c) => c + c).join("") : h;
  return [0, 2, 4].map((i) => parseInt(full.slice(i, i + 2), 16) / 255);
}

const linear = (c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);

export function luminance(rgb) {
  const [r, g, b] = rgb.map(linear);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** Colour `fg` at opacity `alpha` composited over the opaque `bg` (both 0..1 channel arrays). */
export function over(fg, bg, alpha = 1) {
  return fg.map((c, i) => c * alpha + bg[i] * (1 - alpha));
}

export function rgb(hex) {
  return channels(hex);
}

export function contrastRatio(a, b) {
  const la = luminance(a);
  const lb = luminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}
