import { useEffect } from "react";
import { isNum } from "../lib/format";
import { WINDOW_S } from "../lib/live";
import { prepCanvas } from "../lib/spectrum";
import { useFeed } from "../lib/store";
import { C, FONT_MONO } from "../lib/theme";
import type { HistPoint } from "../lib/types";
import { Panel } from "./Panel";
import { useCanvas } from "./useCanvas";

const R_MIN = 1, R_MAX = 1000;

function draw(c: HTMLCanvasElement, history: HistPoint[]) {
  const { ctx, w, h } = prepCanvas(c);
  const L = 40, R = 8, T = 8, B = 20;
  const pw = w - L - R, ph = h - T - B;
  if (pw < 10 || ph < 10) return;
  const tEnd = history.length ? history[history.length - 1].t : 0;
  const xOf = (t: number) => L + pw * (1 - (tEnd - t) / WINDOW_S);
  const lmin = Math.log10(R_MIN), lmax = Math.log10(R_MAX);
  const yOf = (r: number) => T + ph * (1 - (Math.log10(Math.min(Math.max(r, R_MIN), R_MAX)) - lmin) / (lmax - lmin));

  ctx.font = `10px ${FONT_MONO}`;
  ctx.lineWidth = 1;
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  for (const r of [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000]) {
    const y = Math.round(yOf(r)) + 0.5;
    const major = r === 1 || r === 10 || r === 100 || r === 1000;
    ctx.strokeStyle = major ? C.gridStrong : C.grid;
    ctx.beginPath();
    ctx.moveTo(L, y);
    ctx.lineTo(L + pw, y);
    ctx.stroke();
    ctx.fillStyle = major ? C.text : C.dim;
    if (major || ph > 160) ctx.fillText(String(r), L - 6, y);
  }
  ctx.textBaseline = "top";
  ctx.fillStyle = C.dim;
  for (let s = 0; s <= WINDOW_S; s += 30) {
    const x = Math.round(L + pw * (1 - s / WINDOW_S)) + 0.5;
    ctx.strokeStyle = C.grid;
    ctx.beginPath();
    ctx.moveTo(x, T);
    ctx.lineTo(x, T + ph);
    ctx.stroke();
    ctx.textAlign = s === 0 ? "right" : s === WINDOW_S ? "left" : "center";
    ctx.fillText(s === 0 ? "T0" : `−${s}s`, x, T + ph + 6);
  }
  if (!history.length) return;

  ctx.save();
  ctx.beginPath();
  ctx.rect(L, T, pw, ph);
  ctx.clip();

  // contiguous segments of the fused estimate
  const segs: HistPoint[][] = [];
  let cur: HistPoint[] = [];
  for (const p of history) {
    if (isNum(p.range_m)) cur.push(p);
    else if (cur.length) {
      segs.push(cur);
      cur = [];
    }
  }
  if (cur.length) segs.push(cur);

  for (const seg of segs) {
    const withS = seg.filter((p) => isNum(p.range_sigma_m));
    if (withS.length > 1) {
      ctx.beginPath();
      withS.forEach((p, i) => {
        const x = xOf(p.t), y = yOf(p.range_m! + p.range_sigma_m!);
        if (i) ctx.lineTo(x, y);
        else ctx.moveTo(x, y);
      });
      for (let i = withS.length - 1; i >= 0; i--) {
        const p = withS[i];
        ctx.lineTo(xOf(p.t), yOf(Math.max(p.range_m! - p.range_sigma_m!, R_MIN)));
      }
      ctx.closePath();
      ctx.fillStyle = "rgba(92, 255, 138, 0.10)";
      ctx.fill();
    }
    ctx.beginPath();
    seg.forEach((p, i) => {
      const x = xOf(p.t), y = yOf(p.range_m!);
      if (i) ctx.lineTo(x, y);
      else ctx.moveTo(x, y);
    });
    ctx.strokeStyle = C.phosphor;
    ctx.lineWidth = 2;
    ctx.shadowColor = C.phosphor;
    ctx.shadowBlur = 6;
    ctx.stroke();
    ctx.shadowBlur = 0;
    if (seg.length === 1) {
      ctx.fillStyle = C.phosphor;
      ctx.fillRect(xOf(seg[0].t) - 3, yOf(seg[0].range_m!) - 3, 6, 6);
    }
  }

  // simulated truth (dashed)
  ctx.setLineDash([6, 5]);
  ctx.strokeStyle = C.violet;
  ctx.lineWidth = 1.5;
  let open = false;
  ctx.beginPath();
  for (const p of history) {
    if (isNum(p.truth_range_m)) {
      const x = xOf(p.t), y = yOf(p.truth_range_m);
      if (open) ctx.lineTo(x, y);
      else ctx.moveTo(x, y);
      open = true;
    } else open = false;
  }
  ctx.stroke();
  ctx.setLineDash([]);

  // measurements, only where the value changes
  const dots = (key: "passive_range_m" | "radar_range_m", color: string, size: number) => {
    ctx.fillStyle = color;
    let prev: number | null = null;
    for (const p of history) {
      const v = p[key];
      if (!isNum(v)) {
        prev = null;
        continue;
      }
      if (v === prev) continue;
      prev = v;
      ctx.fillRect(xOf(p.t) - size / 2, yOf(v) - size / 2, size, size);
    }
  };
  dots("passive_range_m", C.amber, 4);
  dots("radar_range_m", C.cyan, 5);
  ctx.restore();
}

export function RangeChart() {
  const history = useFeed((s) => s.history);
  const [ref, size] = useCanvas();
  const hasTruth = history.some((p) => isNum(p.truth_range_m));

  useEffect(() => {
    if (ref.current) draw(ref.current, history);
  }, [history, size, ref]);

  return (
    <Panel
      code="03"
      title="DISTANCE / 120 S"
      className="chart"
      right={
        <div className="legend">
          <span className="lg fused">FUSION ±1σ</span>
          <span className="lg passive">PASSIF</span>
          <span className="lg radar">RADAR</span>
          {hasTruth && <span className="lg truth">VÉRITÉ SIM.</span>}
        </div>
      }
    >
      <div className="cv">
        <canvas ref={ref} role="img" aria-label="Distance estimée sur les 120 dernières secondes, échelle logarithmique" />
      </div>
    </Panel>
  );
}
