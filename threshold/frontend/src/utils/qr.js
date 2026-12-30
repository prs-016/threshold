/**
 * Minimal QR Code encoder (ISO/IEC 18004): byte mode, error correction level M,
 * versions 1-40, automatic mask selection by the standard penalty rules.
 *
 * Written for Solana Pay transfer URLs (about 250-320 ASCII bytes, so versions
 * 11-15), with no npm dependency. The structure follows the reference design
 * used by most small encoders (e.g. Project Nayuki's): build the data
 * codewords, add Reed-Solomon error correction per block, interleave, draw the
 * function patterns, place the codewords in the zigzag order, then apply the
 * mask with the lowest penalty and draw the format (and version) bits.
 *
 * encodeQr(text) -> { version, size, mask, modules } where modules[y][x] is
 * true for a dark module. qrToSvgPath(qr, border) gives an SVG path string.
 */

// Error correction level M only. Index = version (1-40); index 0 unused.
const ECC_CODEWORDS_PER_BLOCK_M = [
  -1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26, 26, 28, 28, 28, 28, 28, 28, 28,
  28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28,
];
const NUM_ECC_BLOCKS_M = [
  -1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33,
  35, 37, 38, 40, 43, 45, 47, 49,
];
// Format bits for level M are 0b00 (L=01, M=00, Q=11, H=10).
const ECL_FORMAT_BITS_M = 0;

export const MIN_VERSION = 1;
export const MAX_VERSION = 40;

function getBit(value, i) {
  return ((value >>> i) & 1) !== 0;
}

/** Number of data bits available in a symbol of this version, after all function patterns. */
export function numRawDataModules(version) {
  let result = (16 * version + 128) * version + 64;
  if (version >= 2) {
    const numAlign = Math.floor(version / 7) + 2;
    result -= (25 * numAlign - 10) * numAlign - 55;
    if (version >= 7) result -= 36;
  }
  return result;
}

/** Data codewords (bytes) for this version at level M. */
export function numDataCodewords(version) {
  return Math.floor(numRawDataModules(version) / 8) - ECC_CODEWORDS_PER_BLOCK_M[version] * NUM_ECC_BLOCKS_M[version];
}

function byteCountBits(version) {
  return version <= 9 ? 8 : 16;
}

/** Largest byte-mode payload for a version at level M. */
export function byteCapacity(version) {
  return Math.floor((numDataCodewords(version) * 8 - 4 - byteCountBits(version)) / 8);
}

/** Alignment pattern centre coordinates (ascending) for a version. */
export function alignmentPatternPositions(version) {
  if (version === 1) return [];
  const size = version * 4 + 17;
  const numAlign = Math.floor(version / 7) + 2;
  const step = version === 32 ? 26 : Math.ceil((version * 4 + 4) / (numAlign * 2 - 2)) * 2;
  const result = [6];
  for (let pos = size - 7; result.length < numAlign; pos -= step) result.splice(1, 0, pos);
  return result;
}

// ── Reed-Solomon over GF(2^8) with the QR polynomial x^8 + x^4 + x^3 + x^2 + 1 ──
function gfMultiply(x, y) {
  let z = 0;
  for (let i = 7; i >= 0; i--) {
    z = (z << 1) ^ ((z >>> 7) * 0x11d);
    z ^= ((y >>> i) & 1) * x;
  }
  return z & 0xff;
}

function rsDivisor(degree) {
  const result = new Array(degree).fill(0);
  result[degree - 1] = 1;
  let root = 1;
  for (let i = 0; i < degree; i++) {
    for (let j = 0; j < result.length; j++) {
      result[j] = gfMultiply(result[j], root);
      if (j + 1 < result.length) result[j] ^= result[j + 1];
    }
    root = gfMultiply(root, 0x02);
  }
  return result;
}

export function rsRemainder(data, divisor) {
  const result = new Array(divisor.length).fill(0);
  for (const b of data) {
    const factor = b ^ result.shift();
    result.push(0);
    divisor.forEach((coef, i) => {
      result[i] ^= gfMultiply(coef, factor);
    });
  }
  return result;
}

function utf8Bytes(text) {
  return Array.from(new TextEncoder().encode(String(text)));
}

/** Data codewords (mode, count, bytes, terminator, padding) for a version. */
export function dataCodewords(bytes, version) {
  const capacityBits = numDataCodewords(version) * 8;
  const bits = [];
  const append = (value, len) => {
    for (let i = len - 1; i >= 0; i--) bits.push((value >>> i) & 1);
  };
  append(0b0100, 4); // byte mode
  append(bytes.length, byteCountBits(version));
  bytes.forEach((b) => append(b, 8));
  if (bits.length > capacityBits) throw new Error("data too long for this version");
  append(0, Math.min(4, capacityBits - bits.length)); // terminator
  append(0, (8 - (bits.length % 8)) % 8); // byte align
  for (let pad = 0xec; bits.length < capacityBits; pad ^= 0xec ^ 0x11) append(pad, 8);
  const out = [];
  for (let i = 0; i < bits.length; i += 8) {
    out.push(bits.slice(i, i + 8).reduce((acc, bit) => (acc << 1) | bit, 0));
  }
  return out;
}

/** Split into blocks, add error correction, interleave. */
export function addEccAndInterleave(data, version) {
  const numBlocks = NUM_ECC_BLOCKS_M[version];
  const blockEccLen = ECC_CODEWORDS_PER_BLOCK_M[version];
  const rawCodewords = Math.floor(numRawDataModules(version) / 8);
  const numShortBlocks = numBlocks - (rawCodewords % numBlocks);
  const shortBlockLen = Math.floor(rawCodewords / numBlocks);
  const divisor = rsDivisor(blockEccLen);
  const blocks = [];
  for (let i = 0, k = 0; i < numBlocks; i++) {
    const dat = data.slice(k, k + shortBlockLen - blockEccLen + (i < numShortBlocks ? 0 : 1));
    k += dat.length;
    const ecc = rsRemainder(dat, divisor);
    if (i < numShortBlocks) dat.push(0); // placeholder, skipped below
    blocks.push(dat.concat(ecc));
  }
  const result = [];
  for (let i = 0; i < blocks[0].length; i++) {
    blocks.forEach((block, j) => {
      if (i !== shortBlockLen - blockEccLen || j >= numShortBlocks) result.push(block[i]);
    });
  }
  return result;
}

// ── Matrix construction ──
function makeGrid(size, value) {
  return Array.from({ length: size }, () => new Array(size).fill(value));
}

function drawFunctionPatterns(version, modules, isFunction) {
  const size = modules.length;
  const set = (x, y, dark) => {
    modules[y][x] = dark;
    isFunction[y][x] = true;
  };
  for (let i = 0; i < size; i++) {
    set(6, i, i % 2 === 0);
    set(i, 6, i % 2 === 0);
  }
  const finder = (cx, cy) => {
    for (let dy = -4; dy <= 4; dy++) {
      for (let dx = -4; dx <= 4; dx++) {
        const dist = Math.max(Math.abs(dx), Math.abs(dy));
        const x = cx + dx;
        const y = cy + dy;
        if (x >= 0 && x < size && y >= 0 && y < size) set(x, y, dist !== 2 && dist !== 4);
      }
    }
  };
  finder(3, 3);
  finder(size - 4, 3);
  finder(3, size - 4);
  const align = alignmentPatternPositions(version);
  const last = align.length - 1;
  align.forEach((ay, i) => {
    align.forEach((ax, j) => {
      if ((i === 0 && j === 0) || (i === 0 && j === last) || (i === last && j === 0)) return;
      for (let dy = -2; dy <= 2; dy++) {
        for (let dx = -2; dx <= 2; dx++) set(ax + dx, ay + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
      }
    });
  });
  drawFormatBits(0, modules, isFunction); // reserve; real bits drawn after masking
  drawVersion(version, modules, isFunction);
}

/** 15-bit format word (level M, mask), BCH(15,5) with the standard XOR mask. */
export function formatBits(mask) {
  const data = (ECL_FORMAT_BITS_M << 3) | mask;
  let rem = data;
  for (let i = 0; i < 10; i++) rem = (rem << 1) ^ ((rem >>> 9) * 0x537);
  return ((data << 10) | rem) ^ 0x5412;
}

/** 18-bit version word for versions 7+, BCH(18,6). */
export function versionBits(version) {
  let rem = version;
  for (let i = 0; i < 12; i++) rem = (rem << 1) ^ ((rem >>> 11) * 0x1f25);
  return (version << 12) | rem;
}

function drawFormatBits(mask, modules, isFunction) {
  const size = modules.length;
  const bits = formatBits(mask);
  const set = (x, y, dark) => {
    modules[y][x] = dark;
    isFunction[y][x] = true;
  };
  for (let i = 0; i <= 5; i++) set(8, i, getBit(bits, i));
  set(8, 7, getBit(bits, 6));
  set(8, 8, getBit(bits, 7));
  set(7, 8, getBit(bits, 8));
  for (let i = 9; i < 15; i++) set(14 - i, 8, getBit(bits, i));
  for (let i = 0; i < 8; i++) set(size - 1 - i, 8, getBit(bits, i));
  for (let i = 8; i < 15; i++) set(8, size - 15 + i, getBit(bits, i));
  set(8, size - 8, true); // the dark module
}

function drawVersion(version, modules, isFunction) {
  if (version < 7) return;
  const size = modules.length;
  const bits = versionBits(version);
  for (let i = 0; i < 18; i++) {
    const dark = getBit(bits, i);
    const a = size - 11 + (i % 3);
    const b = Math.floor(i / 3);
    modules[b][a] = dark;
    isFunction[b][a] = true;
    modules[a][b] = dark;
    isFunction[a][b] = true;
  }
}

function drawCodewords(codewords, modules, isFunction) {
  const size = modules.length;
  let i = 0;
  for (let right = size - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5;
    for (let vert = 0; vert < size; vert++) {
      for (let j = 0; j < 2; j++) {
        const x = right - j;
        const upward = ((right + 1) & 2) === 0;
        const y = upward ? size - 1 - vert : vert;
        if (!isFunction[y][x] && i < codewords.length * 8) {
          modules[y][x] = getBit(codewords[i >>> 3], 7 - (i & 7));
          i++;
        }
      }
    }
  }
}

const MASKS = [
  (x, y) => (x + y) % 2 === 0,
  (x, y) => y % 2 === 0,
  (x) => x % 3 === 0,
  (x, y) => (x + y) % 3 === 0,
  (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0,
  (x, y) => ((x * y) % 2) + ((x * y) % 3) === 0,
  (x, y) => (((x * y) % 2) + ((x * y) % 3)) % 2 === 0,
  (x, y) => (((x + y) % 2) + ((x * y) % 3)) % 2 === 0,
];

function applyMask(mask, modules, isFunction) {
  const fn = MASKS[mask];
  for (let y = 0; y < modules.length; y++) {
    for (let x = 0; x < modules.length; x++) {
      if (!isFunction[y][x] && fn(x, y)) modules[y][x] = !modules[y][x];
    }
  }
}

/** ISO/IEC 18004 penalty score (rules N1-N4) of a finished symbol. */
export function penaltyScore(modules) {
  const size = modules.length;
  let score = 0;
  const line = (get) => {
    // N1: runs of 5+ same-colour modules; N3: 1:1:3:1:1 finder-like patterns with 4 light modules on a side.
    let s = 0;
    let runColor = get(0);
    let runLen = 1;
    for (let i = 1; i < size; i++) {
      if (get(i) === runColor) {
        runLen++;
      } else {
        if (runLen >= 5) s += 3 + (runLen - 5);
        runColor = get(i);
        runLen = 1;
      }
    }
    if (runLen >= 5) s += 3 + (runLen - 5);
    const pattern = [true, false, true, true, true, false, true];
    for (let i = 0; i + 7 <= size; i++) {
      if (!pattern.every((dark, k) => get(i + k) === dark)) continue;
      // Modules outside the symbol are the light quiet zone.
      const light = (k) => k < 0 || k >= size || !get(k);
      if ([1, 2, 3, 4].every((k) => light(i - k)) || [7, 8, 9, 10].every((k) => light(i + k))) s += 40;
    }
    return s;
  };
  for (let y = 0; y < size; y++) score += line((x) => modules[y][x]);
  for (let x = 0; x < size; x++) score += line((y) => modules[y][x]);
  // N2: 2x2 blocks of one colour.
  for (let y = 0; y < size - 1; y++) {
    for (let x = 0; x < size - 1; x++) {
      const c = modules[y][x];
      if (c === modules[y][x + 1] && c === modules[y + 1][x] && c === modules[y + 1][x + 1]) score += 3;
    }
  }
  // N4: dark/light balance, 10 points per 5% away from 50%.
  let dark = 0;
  modules.forEach((row) => row.forEach((m) => (dark += m ? 1 : 0)));
  const total = size * size;
  const k = Math.ceil(Math.abs(dark * 20 - total * 10) / total) - 1;
  score += Math.max(0, k) * 10;
  return score;
}

/**
 * Encode text (UTF-8) as a QR Code at level M.
 * options.mask: force a mask 0-7 (default: lowest penalty).
 * options.minVersion / maxVersion: version range (default 1-40).
 */
export function encodeQr(text, options = {}) {
  const bytes = utf8Bytes(text);
  const minVersion = options.minVersion ?? MIN_VERSION;
  const maxVersion = options.maxVersion ?? MAX_VERSION;
  let version = minVersion;
  while (version <= maxVersion && bytes.length > byteCapacity(version)) version++;
  if (version > maxVersion) throw new RangeError(`Text too long for a QR Code (${bytes.length} bytes)`);

  const size = version * 4 + 17;
  const modules = makeGrid(size, false);
  const isFunction = makeGrid(size, false);
  drawFunctionPatterns(version, modules, isFunction);
  drawCodewords(addEccAndInterleave(dataCodewords(bytes, version), version), modules, isFunction);

  let mask = options.mask;
  if (mask == null) {
    let best = Infinity;
    for (let m = 0; m < 8; m++) {
      applyMask(m, modules, isFunction);
      drawFormatBits(m, modules, isFunction);
      const p = penaltyScore(modules);
      if (p < best) {
        best = p;
        mask = m;
      }
      applyMask(m, modules, isFunction); // XOR again to undo
    }
  }
  if (!Number.isInteger(mask) || mask < 0 || mask > 7) throw new RangeError("mask must be 0-7");
  applyMask(mask, modules, isFunction);
  drawFormatBits(mask, modules, isFunction);
  return { version, size, mask, modules };
}

/** One SVG path ("M x y h1 v1 h-1 z" per dark module) with a quiet-zone border. */
export function qrToSvgPath(qr, border = 4) {
  const parts = [];
  qr.modules.forEach((row, y) => {
    row.forEach((dark, x) => {
      if (dark) parts.push(`M${x + border},${y + border}h1v1h-1z`);
    });
  });
  return parts.join("");
}
