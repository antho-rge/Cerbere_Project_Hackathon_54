// Mutable per-frame spectrum state that must see *every* new rsa_spectrum, independently of React rendering:
// max-hold / EMA envelopes, waterfall rows, and the PF_FFT decoder pipeline. Bumps useFeed.rev on each frame.
import { isNum } from "./format";
import { bandOf, specArrays } from "./spectrum";
import { pfFft, useFeed, useView, setView } from "./store";
import type { Spectrum } from "./types";

export const WF_ROWS = 240; // ~2 min at 2 spectra/s
const WF_REWIND_S = 5; // t going back further than this: new stream, start over
export const WF_CAL_RANGE: [number, number] = [-110, -50]; // dBm, calibrated receivers (RSA, sim)
const WF_REL_SPAN = 60; // dB above (noise - 5 dB) when calibrated=false
const EMA_ALPHA = 0.25;

export interface WfRow {
  t: number;
  n: number; // serial, phases the gap hatching so it scrolls with the rows
  p: Float32Array;
  band: [number, number] | null;
}

export const buf = {
  // envelopes, aligned with the full grid
  gridKey: "",
  lastT: null as number | null,
  peak: null as Float64Array | null,
  ema: null as Float64Array | null,
  // waterfall
  wfKey: "",
  wfF: null as number[] | null,
  wfRows: [] as WfRow[],
  wfLastT: null as number | null,
  wfSerial: 0,
  wfGen: 0, // bumped on reset: the renderer rebuilds its buffer
  calibrated: true,
  frozenSpec: null as Spectrum | null,
};

function frameT(spec: Spectrum): number | null {
  return isNum(spec.t) ? spec.t : isNum(spec.t_rx) ? spec.t_rx : null;
}

function wfReset(key: string, f: number[], p: (number | null)[], calibrated: boolean) {
  buf.wfKey = key;
  buf.wfF = f;
  buf.wfRows = [];
  buf.wfGen++;
  buf.calibrated = calibrated;
  if (!useView.getState().wfCustom) {
    if (calibrated) setView({ wfLo: WF_CAL_RANGE[0], wfHi: WF_CAL_RANGE[1] });
    else {
      // relative powers: anchor the fixed scale on the noise floor
      const v = p.filter(isNum).sort((a, b) => a - b);
      const floor = v.length ? v[v.length >> 1] : 0;
      const lo = Math.floor((floor - 5) / 5) * 5;
      setView({ wfLo: lo, wfHi: lo + WF_REL_SPAN });
    }
  }
}

function wfIngest(spec: Spectrum, t: number) {
  const rewind = buf.wfLastT !== null && t <= buf.wfLastT - WF_REWIND_S;
  if (buf.wfLastT !== null && t <= buf.wfLastT && !rewind) return false; // already drawn
  const arr = specArrays(spec);
  if (!arr) return false;
  const calibrated = spec.calibrated !== false;
  const key = (calibrated ? "c:" : "r:") + arr.f.join(",");
  if (key !== buf.wfKey || rewind) wfReset(key, arr.f, arr.p, calibrated);
  buf.wfLastT = t;
  buf.wfRows.push({
    t,
    n: buf.wfSerial++,
    p: Float32Array.from(arr.p, (v) => (v === null ? NaN : v)),
    band: bandOf(spec),
  });
  if (buf.wfRows.length > WF_ROWS) buf.wfRows.shift();
  return true;
}

function envIngest(spec: Spectrum, t: number | null, force = false) {
  const arr = specArrays(spec);
  if (!arr) return;
  if (!force && buf.lastT !== null && t !== null && t === buf.lastT) return;
  buf.lastT = t;
  const key = arr.f.join(",");
  if (key !== buf.gridKey || !buf.peak || buf.peak.length !== arr.f.length) {
    buf.gridKey = key;
    buf.peak = Float64Array.from(arr.p, (v) => (isNum(v) ? v : NaN));
    buf.ema = Float64Array.from(arr.p, (v) => (isNum(v) ? v : NaN));
  } else if (!force) {
    for (let i = 0; i < arr.p.length; i++) {
      const v = arr.p[i];
      if (!isNum(v)) continue;
      buf.peak[i] = isNum(buf.peak[i]) ? Math.max(buf.peak[i], v) : v;
      buf.ema![i] = isNum(buf.ema![i]) ? buf.ema![i] + EMA_ALPHA * (v - buf.ema![i]) : v;
    }
  }
  const api = pfFft();
  if (api) {
    const res = api.processFrame({
      t,
      backend: spec.backend,
      calibrated: spec.calibrated !== false,
      bin_hz: spec.bin_hz,
      rbw_hz: spec.rbw_hz,
      sweep_hz: spec.sweep_hz,
      f_hz: arr.f,
      p_dbm: arr.p,
      ref_dbm: arr.ref,
      peak_dbm: buf.peak,
      ema_dbm: buf.ema,
      roi: useView.getState().roi,
      markers: [],
      emitters: spec.emitters ?? [],
    });
    useFeed.setState({ decoderRes: res });
  }
}

/** Called for every WebSocket state message. */
export function ingestSpectrum(spec: Spectrum | null) {
  if (useView.getState().frozen || !spec) return;
  buf.frozenSpec = spec;
  const t = frameT(spec);
  let changed = false;
  if (t !== null) changed = wfIngest(spec, t);
  const prevT = buf.lastT;
  envIngest(spec, t);
  if (changed || prevT !== buf.lastT) useFeed.setState((s) => ({ rev: s.rev + 1 }));
}

/** Re-run the decoders on the current frame (decoder or ROI changed). */
export function reprocess() {
  const spec = useView.getState().frozen ? buf.frozenSpec : useFeed.getState().last?.spectrum;
  if (spec) envIngest(spec, frameT(spec), true);
}

export function resetPeak() {
  buf.peak = null;
  buf.gridKey = "";
  const spec = useFeed.getState().last?.spectrum;
  if (spec) envIngest(spec, frameT(spec), true);
  useFeed.setState((s) => ({ rev: s.rev + 1 }));
}
