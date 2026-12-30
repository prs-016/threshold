#!/usr/bin/env node
// Draws the THRESHOLD app icons with Node built-ins only (zlib for PNG).
// The mark is the navbar's "activity" pulse line in teal-light on navy.
//   node tools/generate-icons.mjs        -> writes public/icons/*
// Re-run after changing the colours or the mark; the outputs are committed.

import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { deflateSync } from "node:zlib";

export const NAVY = [0x0a, 0x16, 0x28];
export const TEAL_LIGHT = [0x14, 0xbd, 0xac];
// lucide "activity" polyline, in its 24x24 box
const PULSE = [[22, 12], [18, 12], [15, 21], [9, 3], [6, 12], [2, 12]];

const CRC_TABLE = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});

export function crc32(buf) {
  let c = 0xffffffff;
  for (const b of buf) c = CRC_TABLE[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function chunk(type, data) {
  const len = Buffer.alloc(4);
  len.writeUInt32BE(data.length);
  const body = Buffer.concat([Buffer.from(type, "ascii"), data]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(body));
  return Buffer.concat([len, body, crc]);
}

/** RGBA pixels (Uint8Array, width*height*4) to a PNG file buffer. */
export function encodePng(width, height, rgba) {
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr[8] = 8; // bit depth
  ihdr[9] = 6; // RGBA
  const raw = Buffer.alloc((width * 4 + 1) * height);
  for (let y = 0; y < height; y += 1) {
    raw[y * (width * 4 + 1)] = 0; // filter: none
    Buffer.from(rgba.buffer, rgba.byteOffset + y * width * 4, width * 4).copy(raw, y * (width * 4 + 1) + 1);
  }
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", ihdr),
    chunk("IDAT", deflateSync(raw, { level: 9 })),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

function distToSegment(px, py, [ax, ay], [bx, by]) {
  const dx = bx - ax;
  const dy = by - ay;
  const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)));
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

function insideRoundedSquare(x, y, size, radius) {
  const cx = Math.min(Math.max(x, radius), size - radius);
  const cy = Math.min(Math.max(y, radius), size - radius);
  return Math.hypot(x - cx, y - cy) <= radius;
}

/**
 * Render the icon. `maskable` fills the square edge to edge and keeps the mark
 * inside the 80% safe zone; otherwise the background is a rounded square.
 */
export function renderIcon(size, { maskable = false, opaque = false } = {}) {
  const px = new Uint8Array(size * size * 4);
  const markScale = maskable ? 0.5 : 0.62; // share of the icon the 24-unit mark spans
  const unit = (size * markScale) / 20; // the pulse spans x 2..22 (20 units)
  const ox = size / 2 - 12 * unit;
  const oy = size / 2 - 12 * unit;
  const pts = PULSE.map(([x, y]) => [ox + x * unit, oy + y * unit]);
  const half = 1.25 * unit; // stroke width 2.5 units
  const radius = size * 0.22;
  const SS = 4; // 4x4 supersampling for anti-aliasing

  for (let y = 0; y < size; y += 1) {
    for (let x = 0; x < size; x += 1) {
      let bg = 0;
      let fg = 0;
      for (let sy = 0; sy < SS; sy += 1) {
        for (let sx = 0; sx < SS; sx += 1) {
          const fx = x + (sx + 0.5) / SS;
          const fy = y + (sy + 0.5) / SS;
          const inBg = maskable || opaque || insideRoundedSquare(fx, fy, size, radius);
          if (!inBg) continue;
          bg += 1;
          let d = Infinity;
          for (let i = 0; i < pts.length - 1; i += 1) d = Math.min(d, distToSegment(fx, fy, pts[i], pts[i + 1]));
          if (d <= half) fg += 1;
        }
      }
      const n = SS * SS;
      const a = bg / n;
      const f = bg ? fg / bg : 0;
      const o = (y * size + x) * 4;
      for (let c = 0; c < 3; c += 1) px[o + c] = Math.round(NAVY[c] * (1 - f) + TEAL_LIGHT[c] * f);
      px[o + 3] = Math.round(a * 255);
    }
  }
  return px;
}

export function iconSvg() {
  const pts = PULSE.map(([x, y]) => `${(x * 512) / 24},${(y * 512) / 24}`).join(" ");
  // Same proportions as renderIcon (mark spans 62% of the icon, rounded corners at 22%).
  const scale = (512 * 0.62) / 20 / (512 / 24);
  const t = 256 - 256 * scale;
  return [
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" role="img" aria-label="THRESHOLD">',
    '  <rect width="512" height="512" rx="113" fill="#0A1628"/>',
    `  <polyline transform="translate(${t.toFixed(2)} ${t.toFixed(2)}) scale(${scale.toFixed(4)})" points="${pts}" fill="none" stroke="#14BDAC" stroke-width="${((2.5 * 512) / 24).toFixed(2)}" stroke-linecap="round" stroke-linejoin="round"/>`,
    "</svg>",
    "",
  ].join("\n");
}

export const ICONS = [
  { file: "icon-192.png", size: 192 },
  { file: "icon-512.png", size: 512 },
  { file: "maskable-512.png", size: 512, maskable: true },
  { file: "apple-touch-icon.png", size: 180, opaque: true },
  { file: "favicon-32.png", size: 32 },
];

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const out = resolve(dirname(fileURLToPath(import.meta.url)), "../public/icons");
  mkdirSync(out, { recursive: true });
  for (const icon of ICONS) {
    const png = encodePng(icon.size, icon.size, renderIcon(icon.size, icon));
    writeFileSync(resolve(out, icon.file), png);
    console.log(`${icon.file}  ${icon.size}x${icon.size}  ${png.length} bytes`);
  }
  writeFileSync(resolve(out, "icon.svg"), iconSvg());
  console.log("icon.svg");
}
