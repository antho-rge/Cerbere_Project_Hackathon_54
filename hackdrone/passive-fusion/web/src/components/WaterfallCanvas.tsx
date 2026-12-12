import { useEffect, useRef } from "react";
import { buf, WF_ROWS, type WfRow } from "../lib/fftbuf";
import { isNum } from "../lib/format";
import { freqAxis, lowerBound, PLOT_L, PLOT_R, prepCanvas, viewIndices, type FreqAxis } from "../lib/spectrum";
import { useFeed, useView } from "../lib/store";
import { C, FONT_MONO, WF_PALETTES } from "../lib/theme";
import { activeRoi } from "./SpectrumCanvas";
import { useCanvas } from "./useCanvas";

// One row per new rsa_spectrum (deduplicated on its `t`), newest on top, WF_ROWS rows (~2 min at 2 spectra/s).
// Pixels live in an offscreen canvas, one column per CSS pixel: a new spectrum scrolls it down by one row
// (drawImage onto itself) and writes only the new row (putImageData). Full repaint only on resize, zoom,
// palette / scale or frequency-grid change.

const rgba32 = (r: number, g: number, b: number) => ((255 << 24) | (b << 16) | (g << 8) | r) >>> 0; // little-endian
const WF_HATCH_A = rgba32(15, 21, 15), WF_HATCH_B = rgba32(31, 43, 30);
const WF_NODATA = rgba32(7, 10, 7);
const WF_MARK = rgba32(255, 61, 61);

const lutCache = new Map<string, Uint32Array>();
function lutFor(name: string): Uint32Array {
  const hit = lutCache.get(name);
  if (hit) return hit;
  const hex = (WF_PALETTES[name] ?? WF_PALETTES.phosphor).stops;
  const rgb = hex.map((h) => [1, 3, 5].map((k) => parseInt(h.slice(k, k + 2), 16)));
  const lut = new Uint32Array(256);
  const n = rgb.length - 1;
  for (let i = 0; i < 256; i++) {
    const pos = (i / 255) * n;
    const k = Math.min(n - 1, Math.floor(pos));
    const u = pos - k;
    const [a, b] = [rgb[k], rgb[k + 1]];
    lut[i] = rgba32(...(a.map((v, j) => Math.round(v + (b[j] - v) * u)) as [number, number, number]));
  }
  lutCache.set(name, lut);
  return lut;
}

interface WfLayout {
  W: number;
  key: string;
  painted: number; // serial of the newest row in the buffer
  buf: HTMLCanvasElement | null;
  bctx: CanvasRenderingContext2D | null;
  rowImg: ImageData | null;
  rowU32: Uint32Array | null;
  axis: FreqAxis | null;
  colLo: Int32Array | null;
  colHi: Int32Array | null;
}

/** For each buffer column, the range of bins it covers (max-hold), or -1 in a gap. */
function columns(axis: FreqAxis, W: number, viewIdx: Int32Array) {
  const vf = axis.f;
  const lo = new Int32Array(W).fill(-1), hi = new Int32Array(W).fill(-1);
  for (const g of axis.segs) {
    const ca = Math.max(0, Math.floor(g.xa)), cb = Math.min(W, Math.ceil(g.xb));
    const hzAt = (x: number) => g.fa + ((Math.min(Math.max(x, g.xa), g.xb) - g.xa) / (g.xb - g.xa)) * (g.fb - g.fa);
    for (let c = ca; c < cb; c++) {
      let a = lowerBound(vf, hzAt(c) - axis.step / 2, g.i0, g.i1);
      let b = lowerBound(vf, hzAt(c + 1) + axis.step / 2, g.i0, g.i1) - 1;
      a = Math.min(a, g.i1);
      b = Math.max(b, g.i0);
      if (a > b) a = b = Math.min(a, b);
      lo[c] = viewIdx[a];
      hi[c] = viewIdx[b];
    }
  }
  return [lo, hi] as const;
}

function paintRow(L: WfLayout, row: WfRow, lut: Uint32Array, lo: number, hi: number) {
  const out = L.rowU32!, W = L.W, k = 255 / Math.max(hi - lo, 1);
  for (let c = 0; c < W; c++) {
    const a = L.colLo![c];
    if (a < 0) {
      out[c] = (c + row.n) % 6 < 2 ? WF_HATCH_B : WF_HATCH_A;
      continue;
    }
    let v = -Infinity;
    for (let i = a; i <= L.colHi![c]; i++) if (row.p[i] > v) v = row.p[i]; // NaN never wins
    out[c] = v === -Infinity ? WF_NODATA : lut[Math.min(255, Math.max(0, Math.round((v - lo) * k)))];
  }
  if (row.band) {
    for (const hz of row.band) {
      const c = Math.floor(L.axis!.xOf(hz));
      if (c >= 0 && c < W) out[c] = WF_MARK;
    }
  }
}

export function WaterfallCanvas() {
  const [ref, size] = useCanvas();
  const rev = useFeed((s) => s.rev);
  const listen = useFeed((s) => s.last?.channel?.listen_hz ?? null);
  const v = useView();
  const lay = useRef<WfLayout>({
    W: 0, key: "", painted: -1, buf: null, bctx: null, rowImg: null, rowU32: null, axis: null, colLo: null, colHi: null,
  });

  useEffect(() => {
    const c = ref.current;
    if (!c) return;
    const { ctx, w, h } = prepCanvas(c);
    const T = 1, B = 1, pw = w - PLOT_L - PLOT_R, ph = h - T - B;
    if (pw < 10 || ph < 10) return;
    const rows = buf.wfRows;
    ctx.font = `10px ${FONT_MONO}`;
    if (!rows.length || !buf.wfF) {
      ctx.fillStyle = C.dim;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("CHUTE D'EAU : EN ATTENTE DE SPECTRES…", PLOT_L + pw / 2, T + ph / 2);
      return;
    }

    // (re)layout the offscreen buffer, or append the new rows
    const L = lay.current;
    const W = Math.round(pw);
    const viewIdx = viewIndices(buf.wfF, v.zoom, listen);
    const lut = lutFor(v.palette);
    const key = [W, buf.wfGen, viewIdx[0], viewIdx[viewIdx.length - 1], viewIdx.length, v.palette, v.wfLo, v.wfHi].join(":");
    const newest = rows[rows.length - 1].n;
    const fresh = rows.filter((r) => r.n > L.painted);
    if (key !== L.key || !L.buf || fresh.length > WF_ROWS / 2) {
      L.key = key;
      L.W = W;
      L.buf ??= document.createElement("canvas");
      L.buf.width = W;
      L.buf.height = WF_ROWS; // also clears it
      L.bctx = L.buf.getContext("2d");
      L.rowImg = L.bctx!.createImageData(W, 1);
      L.rowU32 = new Uint32Array(L.rowImg.data.buffer);
      L.axis = freqAxis(Array.from(viewIdx, (i) => buf.wfF![i]), 0, W);
      [L.colLo, L.colHi] = columns(L.axis, W, viewIdx);
      const n = rows.length;
      for (let j = 0; j < n; j++) {
        paintRow(L, rows[j], lut, v.wfLo, v.wfHi);
        L.bctx!.putImageData(L.rowImg, 0, n - 1 - j); // newest row at y = 0
      }
    } else {
      for (const row of fresh) {
        L.bctx!.globalCompositeOperation = "copy";
        L.bctx!.drawImage(L.buf, 0, 0, W, WF_ROWS - 1, 0, 1, W, WF_ROWS - 1);
        L.bctx!.globalCompositeOperation = "source-over";
        paintRow(L, row, lut, v.wfLo, v.wfHi);
        L.bctx!.putImageData(L.rowImg!, 0, 0);
      }
    }
    L.painted = newest;

    ctx.fillStyle = C.bg;
    ctx.fillRect(PLOT_L, T, pw, ph);
    ctx.imageSmoothingEnabled = true;
    ctx.drawImage(L.buf!, 0, 0, W, WF_ROWS, PLOT_L, T, pw, ph);
    ctx.strokeStyle = C.gridStrong;
    ctx.lineWidth = 1;
    ctx.strokeRect(PLOT_L + 0.5, T + 0.5, pw - 1, ph - 1);

    // ROI and hover, synchronised with the spectrum
    ctx.save();
    ctx.beginPath();
    ctx.rect(PLOT_L, T, pw, ph);
    ctx.clip();
    const roi = activeRoi(v);
    const vline = (x: number, color: string, dash: number[]) => {
      ctx.strokeStyle = color;
      ctx.setLineDash(dash);
      ctx.beginPath();
      ctx.moveTo(x, T);
      ctx.lineTo(x, T + ph);
      ctx.stroke();
      ctx.setLineDash([]);
    };
    if (roi && L.axis) {
      vline(PLOT_L + L.axis.xOf(roi.f_lo_hz), C.violet, [4, 3]);
      vline(PLOT_L + L.axis.xOf(roi.f_hi_hz), C.violet, [4, 3]);
    }
    if (isNum(v.hoverHz) && L.axis) vline(Math.round(PLOT_L + L.axis.xOf(v.hoverHz)) + 0.5, "rgba(201,214,191,0.5)", [2, 3]);
    ctx.restore();

    // time axis: label the rows 30, 60, 90... s older than the newest one
    const rowH = ph / WF_ROWS, n = rows.length, tNew = rows[n - 1].t;
    ctx.fillStyle = C.dim;
    ctx.strokeStyle = C.gridStrong;
    ctx.textAlign = "right";
    ctx.textBaseline = "top";
    ctx.fillText("0s", PLOT_L - 5, T);
    ctx.textBaseline = "middle";
    let k = 1;
    for (let j = n - 1; j >= 0; j--) {
      if (tNew - rows[j].t < k * 30) continue;
      const y = T + (n - 1 - j + 0.5) * rowH;
      if (y > T + ph - 6) break;
      ctx.fillText(`−${k * 30}s`, PLOT_L - 5, y);
      ctx.beginPath();
      ctx.moveTo(PLOT_L - 3, y);
      ctx.lineTo(PLOT_L, y);
      ctx.stroke();
      k++;
    }
  }, [rev, size, v, listen, ref]);

  return (
    <canvas
      ref={ref}
      className="cv-waterfall"
      role="img"
      aria-label="Chute d'eau du spectre, environ 2 dernières minutes, plus récent en haut"
    />
  );
}
