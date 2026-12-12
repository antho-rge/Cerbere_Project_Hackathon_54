// WebSocket client for /ws (state + 120 s of history at connect) and the small REST calls around it.
import { alertOnVerdict } from "./alert";
import { ingestSpectrum } from "./fftbuf";
import { isNum } from "./format";
import { useFeed } from "./store";
import type { CalSummary, HistPoint, StatePayload } from "./types";

export const WINDOW_S = 120;
const STALE_LINK_S = 5; // no WS message for longer: connection considered lost
const TRUTH_FRESH_S = 2;

let ws: WebSocket | null = null;
let retryMs = 500;
let lastRx = 0;

function lightFrom(msg: StatePayload): HistPoint | null {
  const st = msg.state;
  if (!st) return null;
  const serverT = msg.server?.t;
  const t = isNum(st.t) ? st.t : serverT;
  if (!isNum(t)) return null;
  let truth: number | null = null;
  const tr = msg.truth;
  if (tr && tr.present !== false && isNum(tr.range_m) && isNum(tr.t_rx) && isNum(serverT) && serverT - tr.t_rx <= TRUTH_FRESH_S)
    truth = tr.range_m;
  return {
    t,
    range_m: st.range_m,
    range_sigma_m: st.range_sigma_m,
    passive_range_m: st.passive_range_m,
    radar_range_m: st.radar_range_m,
    truth_range_m: truth,
    verdict: st.verdict,
  };
}

function trim(h: HistPoint[]): HistPoint[] {
  if (!h.length) return h;
  const tEnd = h[h.length - 1].t;
  let i = 0;
  while (i < h.length && h[i].t < tEnd - WINDOW_S) i++;
  return i ? h.slice(i) : h;
}

function onMessage(msg: { type?: string; items?: unknown }) {
  lastRx = performance.now();
  if (msg.type === "history") {
    const items = Array.isArray(msg.items) ? (msg.items as HistPoint[]).filter((h) => h && isNum(h.t)) : [];
    useFeed.setState({ history: trim(items), linkOk: true });
    return;
  }
  if (msg.type !== "state") return;
  const m = msg as unknown as StatePayload;
  try {
    alertOnVerdict(m.state?.verdict);
  } catch (e) {
    console.error(e);
  }
  try {
    ingestSpectrum(m.spectrum);
  } catch (e) {
    console.error(e);
  }
  const p = lightFrom(m);
  const { history } = useFeed.getState();
  const next = p && (!history.length || p.t > history[history.length - 1].t) ? trim([...history, p]) : history;
  useFeed.setState({ last: m, history: next, linkOk: true });
}

function connect() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  try {
    ws = new WebSocket(`${proto}//${location.host}/ws`);
  } catch {
    scheduleReconnect();
    return;
  }
  ws.onopen = () => {
    retryMs = 500;
  };
  ws.onmessage = (ev) => {
    let msg;
    try {
      msg = JSON.parse(ev.data);
    } catch {
      return;
    }
    try {
      onMessage(msg);
    } catch (e) {
      console.error(e);
    }
  };
  ws.onclose = () => {
    ws = null;
    useFeed.setState({ linkOk: false });
    scheduleReconnect();
  };
  ws.onerror = () => {
    try {
      ws?.close();
    } catch {
      /* ignore */
    }
  };
}

function scheduleReconnect() {
  setTimeout(connect, retryMs);
  retryMs = Math.min(retryMs * 2, 5000);
}

export async function refreshCalibration() {
  try {
    const r = await fetch("/api/calibration", { cache: "no-store" });
    useFeed.setState({ models: r.ok ? ((await r.json()) as CalSummary) : null });
  } catch {
    useFeed.setState({ models: null });
  }
}

export async function postJson(url: string, body: unknown): Promise<{ ok: boolean; status: number; json: any }> {
  const r = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const json = await r.json().catch(() => ({}));
  return { ok: r.ok, status: r.status, json };
}

let started = false;
export function startLive() {
  if (started) return;
  started = true;
  connect();
  setInterval(() => {
    const ok = ws !== null && performance.now() - lastRx < STALE_LINK_S * 1000;
    if (ok !== useFeed.getState().linkOk) useFeed.setState({ linkOk: ok });
  }, 1000);
  refreshCalibration();
  setInterval(refreshCalibration, 10000);
}
