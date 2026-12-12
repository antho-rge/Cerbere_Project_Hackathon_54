import { useEffect } from "react";
import { buf } from "../lib/fftbuf";
import { isNum, SIGNATURES } from "../lib/format";
import {
  bandOf,
  freqAxis,
  GAP_FACTOR,
  hatch,
  niceStepMHz,
  PLOT_L,
  PLOT_R,
  prepCanvas,
  specArrays,
  viewIndices,
  type FreqAxis,
  type SpecArrays,
} from "../lib/spectrum";
import { useFeed, useView, type ViewStore } from "../lib/store";
import { C, FONT_MONO } from "../lib/theme";
import type { Spectrum } from "../lib/types";
import { useCanvas } from "./useCanvas";

/** Last axis drawn, shared with the pointer handlers (spectrum and waterfall share the x layout). */
export const axisRef: { axis: FreqAxis | null; arr: SpecArrays | null } = { axis: null, arr: null };

export const activeRoi = (v: Pick<ViewStore, "drag" | "roi">) =>
  v.drag && v.drag.moved
    ? { f_lo_hz: Math.min(v.drag.startHz, v.drag.curHz), f_hi_hz: Math.max(v.drag.startHz, v.drag.curHz) }
    : v.roi;

function draw(c: HTMLCanvasElement, spec: Spectrum | null, v: ViewStore, listen: [number, number][] | null) {
  const { ctx, w, h } = prepCanvas(c);
  const arr = specArrays(spec);
  axisRef.arr = arr;
  if (!arr) {
    axisRef.axis = null;
    ctx.font = `11px ${FONT_MONO}`;
    ctx.fillStyle = C.dim;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("PAS DE SPECTRE REÇU", w / 2, h / 2);
    return;
  }
  const viewIdx = viewIndices(arr.f, v.zoom, listen);
  const pick = <T,>(a: ArrayLike<T>) => Array.from(viewIdx, (i) => a[i]);
  const f = pick(arr.f);
  const rawP = pick(arr.p);
  const rawRef = arr.ref ? pick(arr.ref) : null;
  const peakArr = buf.peak && buf.peak.length === arr.f.length ? buf.peak : null;
  const rawPeak = peakArr ? Array.from(viewIdx, (i) => (isNum(peakArr[i]) ? peakArr[i] : null)) : null;

  const deltaOn = v.delta && rawRef !== null;
  const sub = (a: (number | null)[]) => a.map((x, i) => (isNum(x) && isNum(rawRef![i]) ? x - rawRef![i]! : null));
  const p = deltaOn ? sub(rawP) : rawP;
  const ref = deltaOn ? rawRef!.map((x) => (isNum(x) ? 0 : null)) : rawRef;
  const pk = rawPeak ? (deltaOn ? sub(rawPeak) : rawPeak) : null;

  const L = PLOT_L, R = PLOT_R, T = 6, B = 20;
  const pw = w - L - R, ph = h - T - B;
  if (pw < 10 || ph < 10) return;
  const vals = p.concat(ref ?? [], v.showPeak && pk ? pk : []).filter(isNum);
  if (!vals.length) return;
  let lo = Math.floor((Math.min(...vals) - 5) / 10) * 10, hi = Math.ceil((Math.max(...vals) + 5) / 10) * 10;
  if (deltaOn) {
    lo = Math.min(lo, -10);
    hi = Math.max(hi, 25);
  }
  if (hi - lo < 20) hi = lo + 20;
  const axis = freqAxis(f, L, pw);
  axisRef.axis = axis;
  const xOf = axis.xOf;
  const yOf = (db: number) => T + ph * (1 - (db - lo) / (hi - lo));

  for (const [a, b] of axis.gaps) hatch(ctx, a, T, b - a, ph, C.hatchBg, C.hatchFg);

  // grid
  ctx.font = `10px ${FONT_MONO}`;
  ctx.lineWidth = 1;
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  const dbStep = hi - lo > 80 ? 20 : 10;
  for (let db = lo; db <= hi; db += dbStep) {
    const y = Math.round(yOf(db)) + 0.5;
    ctx.strokeStyle = C.grid;
    ctx.beginPath();
    ctx.moveTo(L, y);
    ctx.lineTo(L + pw, y);
    ctx.stroke();
    ctx.fillStyle = C.dim;
    ctx.fillText((deltaOn && db > 0 ? "+" : "") + String(db).replace("-", "−"), L - 5, y);
  }
  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  let lastLabelX = -Infinity;
  for (const g of axis.segs) {
    const mhzA = g.fa / 1e6, mhzB = g.fb / 1e6;
    const s = niceStepMHz((g.xb - g.xa) / Math.max(mhzB - mhzA, 1e-6));
    for (let m = Math.ceil(mhzA / s) * s; m <= mhzB; m += s) {
      const x = Math.round(xOf(m * 1e6)) + 0.5;
      if (x - lastLabelX < 44) continue;
      ctx.strokeStyle = C.grid;
      ctx.beginPath();
      ctx.moveTo(x, T);
      ctx.lineTo(x, T + ph);
      ctx.stroke();
      ctx.fillStyle = C.dim;
      ctx.fillText(String(m), x, T + ph + 5);
      lastLabelX = x;
    }
  }

  // detected band
  const band = bandOf(spec);
  if (band) {
    const sig = spec?.signature ? SIGNATURES[spec.signature] : undefined;
    const xa = Math.max(L, xOf(band[0])), xb = Math.min(L + pw, xOf(band[1]));
    if (xb > xa) {
      const col = sig ? C.cyan : C.red;
      ctx.fillStyle = sig ? "rgba(56, 217, 255, 0.16)" : "rgba(255, 61, 61, 0.18)";
      ctx.fillRect(xa, T, Math.max(xb - xa, 2), ph);
      ctx.strokeStyle = col;
      ctx.lineWidth = 1;
      ctx.strokeRect(Math.round(xa) + 0.5, T + 0.5, Math.max(Math.round(xb - xa), 2), ph - 1);
      ctx.font = `bold 10px ${FONT_MONO}`;
      ctx.fillStyle = col;
      ctx.textAlign = xa > L + pw - 90 ? "right" : "left";
      ctx.textBaseline = "top";
      ctx.fillText(sig ? sig.toUpperCase() : "CIBLE", ctx.textAlign === "right" ? xb - 4 : xa + 4, T + 4);
    }
  }

  // ROI (active or being dragged)
  const roi = activeRoi(v);
  if (roi) {
    const ra = Math.max(L, xOf(roi.f_lo_hz)), rb = Math.min(L + pw, xOf(roi.f_hi_hz));
    if (rb > ra) {
      ctx.fillStyle = "rgba(197, 155, 255, 0.12)";
      ctx.fillRect(ra, T, rb - ra, ph);
      ctx.strokeStyle = C.violet;
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.moveTo(ra, T);
      ctx.lineTo(ra, T + ph);
      ctx.moveTo(rb, T);
      ctx.lineTo(rb, T + ph);
      ctx.stroke();
      ctx.setLineDash([]);
    }
  }

  const trace = (vs: (number | null)[] | null, color: string, width: number, dash: number[] | null, fill: boolean) => {
    if (!vs) return;
    ctx.save();
    if (dash) ctx.setLineDash(dash);
    ctx.beginPath();
    let open = false;
    for (let i = 0; i < f.length; i++) {
      if (!isNum(vs[i]) || (i > 0 && f[i] - f[i - 1] > GAP_FACTOR * axis.step)) open = false;
      if (!isNum(vs[i])) continue;
      const x = xOf(f[i]), y = yOf(vs[i]!);
      if (open) ctx.lineTo(x, y);
      else ctx.moveTo(x, y);
      open = true;
    }
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    if (fill) {
      ctx.shadowColor = color;
      ctx.shadowBlur = 4;
    }
    ctx.stroke();
    ctx.shadowBlur = 0;
    if (fill) {
      ctx.setLineDash([]);
      const grad = ctx.createLinearGradient(0, T, 0, T + ph);
      grad.addColorStop(0, "rgba(92, 255, 138, 0.20)");
      grad.addColorStop(1, "rgba(92, 255, 138, 0)");
      for (const g of axis.segs) {
        ctx.beginPath();
        let started = false, lastX = g.xa;
        for (let i = g.i0; i <= g.i1; i++) {
          if (!isNum(vs[i])) continue;
          const x = xOf(f[i]), y = yOf(vs[i]!);
          if (!started) {
            ctx.moveTo(x, T + ph);
            ctx.lineTo(x, y);
            started = true;
          } else ctx.lineTo(x, y);
          lastX = x;
        }
        if (started) {
          ctx.lineTo(lastX, T + ph);
          ctx.closePath();
          ctx.fillStyle = grad;
          ctx.fill();
        }
      }
    }
    ctx.restore();
  };

  ctx.save();
  ctx.beginPath();
  ctx.rect(L, T, pw, ph);
  ctx.clip();
  if (deltaOn) {
    const yThr = yOf(5); // +5 dB detection threshold guide
    ctx.strokeStyle = "rgba(255, 61, 61, 0.5)";
    ctx.setLineDash([5, 4]);
    ctx.beginPath();
    ctx.moveTo(L, yThr);
    ctx.lineTo(L + pw, yThr);
    ctx.stroke();
    ctx.setLineDash([]);
  }
  trace(ref, C.dim, 1, [4, 3], false);
  if (v.showPeak && pk) trace(pk, "rgba(255, 181, 46, 0.7)", 1, null, false);
  trace(p, C.phosphor, 1.5, null, true);

  if (isNum(v.hoverHz)) {
    const hx = Math.round(xOf(v.hoverHz)) + 0.5;
    if (hx >= L && hx <= L + pw) {
      ctx.strokeStyle = "rgba(201, 214, 191, 0.5)";
      ctx.lineWidth = 1;
      ctx.setLineDash([2, 3]);
      ctx.beginPath();
      ctx.moveTo(hx, T);
      ctx.lineTo(hx, T + ph);
      ctx.stroke();
      ctx.setLineDash([]);
    }
  }
  ctx.restore();

  ctx.strokeStyle = C.gridStrong;
  ctx.strokeRect(L + 0.5, T + 0.5, pw - 1, ph - 1);
  if (deltaOn) {
    ctx.font = `10px ${FONT_MONO}`;
    ctx.fillStyle = C.dim;
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.fillText("Δ RÉF (dB)", L + 6, T + 4);
  }
}

export function SpectrumCanvas() {
  const [ref, size] = useCanvas();
  const live = useFeed((s) => s.last?.spectrum ?? null);
  const listen = useFeed((s) => s.last?.channel?.listen_hz ?? null);
  const rev = useFeed((s) => s.rev);
  const v = useView();
  const spec = v.frozen ? buf.frozenSpec : live;

  useEffect(() => {
    if (ref.current) draw(ref.current, spec, v, listen);
  }, [spec, v, listen, rev, size, ref]);

  return (
    <canvas
      ref={ref}
      className="cv-spectrum"
      role="img"
      aria-label="Spectre : puissance (dBm) en fonction de la fréquence (MHz)"
    />
  );
}
