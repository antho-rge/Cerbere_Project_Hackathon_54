import { ORDER_KINDS, type OrderKind, type OrderParams, type TrackState } from "../../shared/protocol.ts";

export const DEFAULT_ORDER_DURATION_MS = 10_000;
export const MAX_ORDER_DURATION_MS = 120_000;
const MAX_CAPTURE_MS = 10_000;
const MAX_CAPTURE_RATE_HZ = 60_000_000;
const MAX_WATCH_SPAN_HZ = 500_000_000;
const MIN_FREQ_HZ = 1_000_000;
const MAX_FREQ_HZ = 6_500_000_000;
const MAC_PATTERN = /^[0-9a-f]{2}(:[0-9a-f]{2}){5}$/;

export type ParamsCheck = { ok: true; params: OrderParams } | { ok: false; reason: string };

type TrackLookup = (trackId: string) => TrackState | undefined;

type ParamsRule = (params: OrderParams, findTrack: TrackLookup) => ParamsCheck;

const RULES: Record<OrderKind, ParamsRule> = {
  watchBand: (params) => {
    if (!isFrequency(params.lowHz) || !isFrequency(params.highHz) || params.lowHz >= params.highHz) return refuse("lowHz et highHz attendus, lowHz < highHz");
    if (params.highHz - params.lowHz > MAX_WATCH_SPAN_HZ) return refuse("bande trop large (500 MHz au plus)");
    return accept({ lowHz: params.lowHz, highHz: params.highHz, durationMs: durationOf(params) });
  },
  lockChannel: (params) =>
    isFrequency(params.freqHz) ? accept({ freqHz: params.freqHz, durationMs: durationOf(params) }) : refuse("freqHz attendu"),
  followMac: (params) => {
    const mac = typeof params.mac === "string" ? params.mac.trim().toLowerCase() : "";
    return MAC_PATTERN.test(mac) ? accept({ mac, durationMs: durationOf(params) }) : refuse("adresse MAC attendue (aa:bb:cc:dd:ee:ff)");
  },
  captureIq: (params) => {
    if (!isFrequency(params.centerHz)) return refuse("centerHz attendu");
    if (!isPositive(params.rateHz) || params.rateHz > MAX_CAPTURE_RATE_HZ) return refuse("rateHz attendu (60 MHz au plus)");
    return accept({ centerHz: params.centerHz, rateHz: params.rateHz, durationMs: Math.min(MAX_CAPTURE_MS, durationOf(params)) });
  },
  bearingSweep: (params, findTrack) => withTrack(params, findTrack),
  identify: (params, findTrack) => withTrack(params, findTrack),
  decodeDroneId: (params) =>
    isFrequency(params.centerHz) ? accept({ centerHz: params.centerHz, durationMs: durationOf(params) }) : refuse("centerHz attendu"),
};

export function isOrderKind(value: unknown): value is OrderKind {
  return typeof value === "string" && (ORDER_KINDS as readonly string[]).includes(value);
}

export function checkOrderParams(order: OrderKind, params: unknown, findTrack: TrackLookup): ParamsCheck {
  if (typeof params !== "object" || params === null || Array.isArray(params)) return refuse("params attendu (objet)");
  return RULES[order](params as OrderParams, findTrack);
}

function withTrack(params: OrderParams, findTrack: TrackLookup): ParamsCheck {
  const track = typeof params.trackId === "string" ? findTrack(params.trackId) : undefined;
  if (!track) return refuse("trackId inconnu");
  return accept({
    trackId: track.trackId,
    freqHz: track.freqHz,
    ...(track.mac ? { mac: track.mac } : {}),
    durationMs: durationOf(params),
  });
}

function durationOf(params: OrderParams): number {
  return isPositive(params.durationMs) ? Math.min(MAX_ORDER_DURATION_MS, Math.round(params.durationMs)) : DEFAULT_ORDER_DURATION_MS;
}

function isFrequency(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= MIN_FREQ_HZ && value <= MAX_FREQ_HZ;
}

function isPositive(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value > 0;
}

function accept(params: OrderParams): ParamsCheck {
  return { ok: true, params };
}

function refuse(reason: string): ParamsCheck {
  return { ok: false, reason };
}
