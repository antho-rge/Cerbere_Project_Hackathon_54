// Bounded channel selection (POST /api/channel) shared by the spectrum header chips and the SIGINT drawer.
import { create } from "zustand";
import { fmt } from "./format";
import { postJson } from "./live";
import { setView, useFeed } from "./store";
import type { ChannelState } from "./types";

interface ChanUi {
  busy: boolean;
  msg: string;
  kind: "" | "ok" | "warn" | "err";
}

export const useChanUi = create<ChanUi>(() => ({ busy: false, msg: "", kind: "" }));

// a selection message fades after a while: the spectrum header shows the active band anyway
let clearTimer: ReturnType<typeof setTimeout> | undefined;
useChanUi.subscribe((s, prev) => {
  if (s.msg === prev.msg || !s.msg) return;
  clearTimeout(clearTimer);
  clearTimer = setTimeout(() => useChanUi.setState({ msg: "", kind: "" }), 8000);
});

// pf-detect default listening bands (pf.config.SCAN_BANDS_HZ), until the first spectrum gives the real ones
export const DEFAULT_BOUNDS: [number, number][] = [
  [2.4e9, 2.5e9],
  [5.645e9, 6.2e9],
];

export function boundsExtent(ch: ChannelState | null | undefined): [number, number] {
  const b = ch?.bounds_hz?.length ? ch.bounds_hz : DEFAULT_BOUNDS;
  let lo = Infinity, hi = -Infinity;
  for (const [a, z] of b) {
    if (a < lo) lo = a;
    if (z > hi) hi = z;
  }
  return Number.isFinite(lo) && Number.isFinite(hi) ? [lo, hi] : [2.4e9, 6.2e9];
}

export function clampToBounds(ch: ChannelState | null | undefined, loHz: number, hiHz: number): [number, number] {
  const [bMin, bMax] = boundsExtent(ch);
  let lo = Math.max(bMin, Math.min(bMax, Math.min(loHz, hiHz)));
  let hi = Math.max(bMin, Math.min(bMax, Math.max(loHz, hiHz)));
  if (hi - lo < 200e3) {
    const mid = 0.5 * (lo + hi);
    lo = Math.max(bMin, mid - 500e3);
    hi = Math.min(bMax, lo + 1e6);
  }
  return [lo, hi];
}

export function nearestChannelName(ch: ChannelState | null | undefined, hz: number): string | null {
  let best: string | null = null, bestDist = Infinity;
  for (const c of ch?.channels ?? []) {
    if (c.id.endsWith("_full")) continue;
    const d = Math.abs(hz - c.center_hz);
    if (d <= c.bw_hz / 2 && d < bestDist) {
      best = c.label.split("·")[0].trim();
      bestDist = d;
    }
  }
  return best;
}

const fmtBands = (b: [number, number][]) => b.map(([a, z]) => `${fmt(a / 1e6, 1)}–${fmt(z / 1e6, 1)} MHz`).join(", ");

export async function postChannel(body: Record<string, unknown>) {
  if (useChanUi.getState().busy) return;
  useChanUi.setState({ busy: true, msg: "", kind: "" });
  try {
    const { ok, status, json } = await postJson("/api/channel", body);
    if (!ok) {
      useChanUi.setState({ msg: json?.error || `Sélection refusée (${status})`, kind: "err" });
      return;
    }
    setView({ zoom: null });
    // mirror the new channel at once; the next push confirms it
    const last = useFeed.getState().last;
    if (last) useFeed.setState({ last: { ...last, channel: json as ChannelState } });
    const fwd = json.forwarded === true ? " (récepteur mis à jour)" : " (vue locale)";
    if (Array.isArray(json.listen_hz) && json.listen_hz.length) {
      useChanUi.setState(
        json.clamped === true
          ? { msg: `Borné aux limites disponibles : ${fmtBands(json.listen_hz)}${fwd}`, kind: "warn" }
          : { msg: `Canal actif : ${fmtBands(json.listen_hz)}${fwd}`, kind: "ok" },
      );
    } else {
      useChanUi.setState({ msg: "Toutes les bandes actives" + (json.forwarded === true ? " (balayage complet)" : ""), kind: "ok" });
    }
  } catch {
    useChanUi.setState({ msg: "Serveur injoignable.", kind: "err" });
  } finally {
    useChanUi.setState({ busy: false });
  }
}

/** Relearn the detector reference (POST /api/detect/relearn): drone and remote must be off. */
export async function relearnReference(): Promise<boolean> {
  try {
    const { ok, status, json } = await postJson("/api/detect/relearn", {});
    if (ok) {
      useChanUi.setState({ msg: "Nouvelle référence en cours d'apprentissage : garder le drone éteint.", kind: "warn" });
      return true;
    }
    useChanUi.setState({ msg: `Réapprentissage refusé (${status})${json?.error ? " : " + json.error : ""}.`, kind: "err" });
  } catch {
    useChanUi.setState({ msg: "Serveur injoignable.", kind: "err" });
  }
  return false;
}

/** Toggle full-spectrum receiver sweep (9 kHz–6.2 GHz on RSA, 1 MHz–6 GHz on HackRF). */
export async function toggleFullSpectrum(enabled: boolean): Promise<boolean> {
  if (useChanUi.getState().busy) return false;
  useChanUi.setState({ busy: true, msg: "", kind: "" });
  try {
    const { ok, status, json } = await postJson("/api/detect/full-spectrum", { enabled });
    if (!ok) {
      useChanUi.setState({ msg: json?.error || `Mode plein spectre refusé (${status})`, kind: "err" });
      return false;
    }
    setView({ zoom: null, roi: null });
    const last = useFeed.getState().last;
    if (last) useFeed.setState({ last: { ...last, channel: json as ChannelState } });
    const rb = json?.receiver_bounds_hz;
    const span = Array.isArray(rb) && rb.length === 2 ? `${fmt(rb[0] / 1e6, rb[0] < 1e6 ? 3 : 0)}–${fmt(rb[1] / 1e6, 0)} MHz` : "tout le spectre";
    useChanUi.setState(
      enabled
        ? { msg: `Plein spectre activé (${span}) : balayage récepteur élargi.`, kind: "warn" }
        : { msg: "Retour aux bandes drone par défaut.", kind: "ok" },
    );
    return true;
  } catch {
    useChanUi.setState({ msg: "Serveur injoignable.", kind: "err" });
    return false;
  } finally {
    useChanUi.setState({ busy: false });
  }
}
