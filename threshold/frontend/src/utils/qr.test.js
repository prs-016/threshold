import { describe, expect, it } from "vitest";

import {
  addEccAndInterleave,
  alignmentPatternPositions,
  byteCapacity,
  dataCodewords,
  encodeQr,
  formatBits,
  qrToSvgPath,
  versionBits,
} from "./qr";
import reference from "./qr.reference.json";

const SOLANA_URL = reference.cases[3].text;

// ISO/IEC 18004 Table 7, byte mode capacity at level M, versions 1-40.
const M_BYTE_CAPACITY = [
  14, 26, 42, 62, 84, 106, 122, 152, 180, 213, 251, 287, 331, 362, 412, 450, 504, 560, 624, 666, 711, 779, 857, 911,
  997, 1059, 1125, 1190, 1264, 1370, 1452, 1538, 1628, 1722, 1809, 1911, 1989, 2099, 2213, 2331,
];

const toRows = (qr) => qr.modules.map((row) => row.map((m) => (m ? "1" : "0")).join(""));

describe("QR tables and BCH codes", () => {
  it("byte capacities match the standard for every version at level M", () => {
    expect(Array.from({ length: 40 }, (_, i) => byteCapacity(i + 1))).toEqual(M_BYTE_CAPACITY);
  });

  it("format bits match the standard's level M table", () => {
    const expected = [
      "101010000010010", "101000100100101", "101111001111100", "101101101001011",
      "100010111111001", "100000011001110", "100111110010111", "100101010100000",
    ];
    expect(expected.map((_, mask) => formatBits(mask).toString(2).padStart(15, "0"))).toEqual(expected);
  });

  it("version bits match the standard (Annex D)", () => {
    expect(versionBits(7).toString(2).padStart(18, "0")).toBe("000111110010010100");
    expect(versionBits(10).toString(2).padStart(18, "0")).toBe("001010010011010011");
    expect(versionBits(40).toString(2).padStart(18, "0")).toBe("101000110001101001");
  });

  it("alignment pattern positions match the standard (Annex E)", () => {
    expect(alignmentPatternPositions(1)).toEqual([]);
    expect(alignmentPatternPositions(2)).toEqual([6, 18]);
    expect(alignmentPatternPositions(7)).toEqual([6, 22, 38]);
    expect(alignmentPatternPositions(13)).toEqual([6, 34, 62]);
    expect(alignmentPatternPositions(32)).toEqual([6, 34, 60, 86, 112, 138]);
    expect(alignmentPatternPositions(40)).toEqual([6, 30, 58, 86, 114, 142, 170]);
  });

  it("Reed-Solomon matches the standard's worked example (Annex I, 1-M)", () => {
    // "01234567" in numeric mode: the data codewords and error correction from the standard.
    const data = [0x10, 0x20, 0x0c, 0x56, 0x61, 0x80, 0xec, 0x11, 0xec, 0x11, 0xec, 0x11, 0xec, 0x11, 0xec, 0x11];
    expect(addEccAndInterleave(data, 1).slice(16)).toEqual([0xa5, 0x24, 0xd4, 0xc1, 0xed, 0x36, 0xc7, 0x87, 0x2c, 0x55]);
  });

  it("builds byte-mode data codewords with terminator and pad bytes", () => {
    expect(dataCodewords([0x78], 1)).toEqual([0x40, 0x17, 0x80, 0xec, 0x11, 0xec, 0x11, 0xec, 0x11, 0xec, 0x11, 0xec, 0x11, 0xec, 0x11, 0xec]);
  });
});

describe("encodeQr", () => {
  it.each(reference.cases.map((c) => [c.version, c.mask, c]))(
    "version %i mask %i is module-for-module identical to an independent encoder",
    (_version, _mask, c) => {
      const qr = encodeQr(c.text, { mask: c.mask });
      expect(qr.version).toBe(c.version);
      expect(toRows(qr)).toEqual(c.rows);
    }
  );

  it("picks the smallest version and has finder, timing and dark modules in place", () => {
    const qr = encodeQr(SOLANA_URL);
    expect(qr.version).toBe(13);
    expect(qr.size).toBe(4 * 13 + 17);
    const finder = ["1111111", "1000001", "1011101", "1011101", "1011101", "1000001", "1111111"];
    const block = (x0, y0) => qr.modules.slice(y0, y0 + 7).map((row) => row.slice(x0, x0 + 7).map((m) => (m ? "1" : "0")).join(""));
    expect(block(0, 0)).toEqual(finder);
    expect(block(qr.size - 7, 0)).toEqual(finder);
    expect(block(0, qr.size - 7)).toEqual(finder);
    for (let i = 8; i < qr.size - 8; i++) {
      expect(qr.modules[6][i]).toBe(i % 2 === 0);
      expect(qr.modules[i][6]).toBe(i % 2 === 0);
    }
    expect(qr.modules[qr.size - 8][8]).toBe(true);
    // Both copies of the format bits agree with the chosen mask.
    const bits = formatBits(qr.mask);
    const firstCopy = [0, 1, 2, 3, 4, 5, 7, 8].map((y) => qr.modules[y][8]);
    expect(firstCopy).toEqual([0, 1, 2, 3, 4, 5, 6, 7].map((i) => ((bits >>> i) & 1) === 1));
    const secondCopy = Array.from({ length: 8 }, (_, i) => qr.modules[8][qr.size - 1 - i]);
    expect(secondCopy).toEqual(firstCopy);
  });

  it("is deterministic and encodes UTF-8", () => {
    const a = encodeQr(SOLANA_URL);
    expect(encodeQr(SOLANA_URL)).toEqual(a);
    expect(encodeQr("é").version).toBe(1);
    expect(encodeQr("a".repeat(14)).version).toBe(1);
    expect(encodeQr("a".repeat(15)).version).toBe(2);
    expect(encodeQr("a".repeat(214)).version).toBe(11); // 16-bit length field from version 10
  });

  it("rejects text that does not fit", () => {
    expect(() => encodeQr("a".repeat(2332))).toThrow(RangeError);
    expect(() => encodeQr("a".repeat(30), { maxVersion: 2 })).toThrow(RangeError);
    expect(() => encodeQr("a", { mask: 8 })).toThrow(RangeError);
  });

  it("renders one SVG path square per dark module inside the quiet zone", () => {
    const qr = encodeQr("THRESHOLD", { mask: 3 });
    const path = qrToSvgPath(qr, 4);
    const squares = path.match(/M\d+,\d+h1v1h-1z/g);
    const dark = qr.modules.flat().filter(Boolean).length;
    expect(squares).toHaveLength(dark);
    expect(path.startsWith("M4,4h1v1h-1z")).toBe(true); // top-left finder corner
  });
});
