import { isNum } from "./format";
import type { Spectrum } from "./types";

// Piecewise-linear frequency axis: each contiguous run of bins (2.4 GHz, 5.8 GHz, ...) gets a width proportional
// to its span, separated by a fixed hatched gap, so that the bands are not squeezed into a few pixels of a linear
// 2.4-5.9 GHz axis. Spectrum and waterfall share it.
export const PLOT_L = 48;
export const PLOT_R = 10;
const GAP_PX = 22;
export const GAP_FACTOR = 4; // a frequency step this many times the median step is a gap

export interface SpecArrays {
  f: number[];
  p: (number | null)[];
  ref: (number | null)[] | null;
}

/** Finite, ascending copies of f_hz / p_dbm / ref_dbm (null where not a number). */
export function specArrays(spec: Spectrum | null | undefined): SpecArrays | null {
  const f = spec?.f_hz, p = spec?.p_dbm, ref = spec?.ref_dbm;
  if (!Array.isArray(f) || !Array.isArray(p)) return null;
  const idx: number[] = [];
  const n = Math.min(f.length, p.length);
  for (let i = 0; i < n; i++) if (isNum(f[i])) idx.push(i);
  if (idx.length < 2) return null;
  for (let k = 1; k < idx.length; k++) {
    if ((f[idx[k]] as number) < (f[idx[k - 1]] as number)) {
      idx.sort((a, b) => (f[a] as number) - (f[b] as number));
      break;
    }
  }
  const pick = (arr: (number | null)[]) => idx.map((i) => (isNum(arr[i]) ? (arr[i] as number) : null));
  return { f: idx.map((i) => f[i] as number), p: pick(p), ref: Array.isArray(ref) ? pick(ref) : null };
}

export interface Seg {
  i0: number;
  i1: number;
  fa: number;
  fb: number;
  xa: number;
  xb: number;
}

export interface FreqAxis {
  f: number[];
  segs: Seg[];
  gaps: [number, number][];
  step: number;
  xOf: (hz: number) => number;
  hzOf: (px: number) => number;
}

export function freqAxis(f: number[], x0: number, width: number): FreqAxis {
  const n = f.length;
  const d: number[] = [];
  for (let i = 1; i < n; i++) if (f[i] > f[i - 1]) d.push(f[i] - f[i - 1]);
  d.sort((a, b) => a - b);
  const step = d.length ? d[d.length >> 1] : 1;
  const segs: Seg[] = [];
  let i0 = 0;
  for (let i = 1; i <= n; i++) {
    if (i === n || f[i] - f[i - 1] > GAP_FACTOR * step) {
      segs.push({ i0, i1: i - 1, fa: f[i0] - step / 2, fb: f[i - 1] + step / 2, xa: 0, xb: 0 });
      i0 = i;
    }
  }
  const nGap = segs.length - 1;
  const gapPx = nGap ? Math.min(GAP_PX, (width * 0.15) / nGap) : 0;
  const usable = width - gapPx * nGap;
  const span = segs.reduce((s, g) => s + (g.fb - g.fa), 0);
  let x = x0;
  for (const g of segs) {
    g.xa = x;
    g.xb = x + (usable * (g.fb - g.fa)) / span;
    x = g.xb + gapPx;
  }
  const xOf = (hz: number): number => {
    if (hz <= segs[0].fa) return segs[0].xa;
    for (let k = 0; k < segs.length; k++) {
      const g = segs[k];
      if (hz > g.fb) continue;
      if (hz >= g.fa) return g.xa + ((g.xb - g.xa) * (hz - g.fa)) / (g.fb - g.fa);
      const q = segs[k - 1]; // hz lies in the gap between q and g (k > 0 here)
      return q.xb + ((g.xa - q.xb) * (hz - q.fb)) / (g.fa - q.fb);
    }
    return segs[segs.length - 1].xb;
  };
  const hzOf = (px: number): number => {
    if (px <= segs[0].xa) return segs[0].fa;
    for (let k = 0; k < segs.length; k++) {
      const g = segs[k];
      if (px <= g.xb) {
        if (px >= g.xa) return g.fa + ((px - g.xa) / Math.max(g.xb - g.xa, 1e-6)) * (g.fb - g.fa);
        const q = segs[k - 1];
        return q.fb + ((px - q.xb) / Math.max(g.xa - q.xb, 1e-6)) * (g.fa - q.fb);
      }
    }
    return segs[segs.length - 1].fb;
  };
  const gaps: [number, number][] = [];
  for (let k = 1; k < segs.length; k++) gaps.push([segs[k - 1].xb, segs[k].xa]);
  return { f, segs, gaps, step, xOf, hzOf };
}

/** First i in [lo, hi] with a[i] >= v, else hi + 1. */
export function lowerBound(a: ArrayLike<number>, v: number, lo: number, hi: number): number {
  hi += 1;
  while (lo < hi) {
    const m = (lo + hi) >> 1;
    if (a[m] < v) lo = m + 1;
    else hi = m;
  }
  return lo;
}

export function nearestBin(f: number[], hz: number): number {
  const idx = lowerBound(f, hz, 0, f.length - 1);
  if (idx >= f.length) return f.length - 1;
  return idx > 0 && hz - f[idx - 1] < f[idx] - hz ? idx - 1 : idx;
}

export function niceStepMHz(pxPerMHz: number): number {
  for (const s of [1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000]) if (s * pxPerMHz >= 64) return s;
  return 1000;
}

export function bandOf(spec: Spectrum | null | undefined): [number, number] | null {
  const band = spec?.band_hz;
  if (!Array.isArray(band) || band.length !== 2 || !isNum(band[0]) || !isNum(band[1])) return null;
  return [Math.min(band[0], band[1]), Math.max(band[0], band[1])];
}

/**
 * Bins shown: the local zoom if any, else the listened channel when the backend did not already slice f_hz
 * (offline / replay), else everything.
 */
export function viewIndices(f: number[], zoom: [number, number] | null, listen: [number, number][] | null): Int32Array {
  let ranges: [number, number][] | null = null;
  if (zoom) ranges = [zoom];
  else if (listen && listen.length) {
    const lMin = listen[0][0], lMax = listen[listen.length - 1][1];
    if (f[0] < lMin - 2e6 || f[f.length - 1] > lMax + 2e6) ranges = listen;
  }
  const all = () => Int32Array.from(f, (_, i) => i);
  if (!ranges) return all();
  const idx: number[] = [];
  for (let i = 0; i < f.length; i++) {
    for (const [lo, hi] of ranges) {
      if (f[i] >= lo && f[i] <= hi) {
        idx.push(i);
        break;
      }
    }
  }
  return idx.length >= 2 ? Int32Array.from(idx) : all();
}

export function hatch(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, bg: string, fg: string) {
  ctx.save();
  ctx.beginPath();
  ctx.rect(x, y, w, h);
  ctx.clip();
  ctx.fillStyle = bg;
  ctx.fillRect(x, y, w, h);
  ctx.strokeStyle = fg;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  for (let s = -h; s < w; s += 7) {
    ctx.moveTo(x + s, y + h);
    ctx.lineTo(x + s + h, y);
  }
  ctx.stroke();
  ctx.restore();
}

/** Size a canvas to its CSS box at device pixel ratio, clear it, return a context in CSS pixels. */
export function prepCanvas(c: HTMLCanvasElement) {
  const dpr = window.devicePixelRatio || 1;
  const w = Math.max(c.clientWidth, 50), h = Math.max(c.clientHeight, 50);
  if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
    c.width = Math.round(w * dpr);
    c.height = Math.round(h * dpr);
  }
  const ctx = c.getContext("2d")!;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}
