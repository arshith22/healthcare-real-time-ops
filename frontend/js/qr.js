/**
 * Deterministic SVG Barcode & Matrix QR Label Generator (Bonus Feature)
 */

function hashStr(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

export function generateQrSvg(text, size = 128) {
  const grid = 15;
  const cell = Math.floor(size / (grid + 2));
  const total = cell * (grid + 2);
  let seed = hashStr(text);

  const isFinder = (r, c) =>
    (r < 5 && c < 5) || (r < 5 && c >= grid - 5) || (r >= grid - 5 && c < 5);

  const finderVal = (r, c) => {
    const lr = r >= grid - 5 ? r - (grid - 5) : r;
    const lc = c >= grid - 5 ? c - (grid - 5) : c;
    if (lr === 0 || lr === 4 || lc === 0 || lc === 4) return true;
    if (lr === 2 && lc === 2) return true;
    return false;
  };

  let rects = "";
  for (let r = 0; r < grid; r++) {
    for (let c = 0; c < grid; c++) {
      let dark = false;
      if (isFinder(r, c)) {
        dark = finderVal(r, c);
      } else {
        seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
        dark = ((seed >>> 24) & 1) === 1;
      }
      if (dark) {
        rects += `<rect x="${(c + 1) * cell}" y="${(r + 1) * cell}" width="${cell}" height="${cell}" fill="#0f172a"/>`;
      }
    }
  }

  return `<svg viewBox="0 0 ${total} ${total}" width="${size}" height="${size}" style="background:#fff;border:1px solid #cbd5e1;border-radius:6px">${rects}</svg>`;
}

export function generateBarcodeSvg(code, width = 220, height = 52) {
  let x = 10;
  let bars = "";
  const chars = String(code || "000000");
  for (let i = 0; i < chars.length; i++) {
    const v = chars.charCodeAt(i);
    for (let b = 0; b < 4; b++) {
      const w = ((v >> b) & 1) ? 3 : 1.5;
      if (b % 2 === 0 && x + w < width - 10) {
        bars += `<rect x="${x}" y="6" width="${w}" height="${height - 20}" fill="#0f172a" />`;
      }
      x += w + 1.5;
    }
  }
  return `
    <svg viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" style="background:#fff;border:1px solid #cbd5e1;border-radius:6px">
      ${bars}
      <text x="${width / 2}" y="${height - 4}" text-anchor="middle" font-family="monospace" font-size="10" fill="#0f172a">${chars}</text>
    </svg>
  `;
}
