import type { HeardCounts } from "./protocol.ts";

export type EmitterKind = "wifi" | "ble";

export type DroneReason = "agent" | "remote-id" | "reseau" | "prefixe-mac";

export type ObserverFix = { nodeId: string; lat: number; lon: number; accM: number | null; t: number };

export type HeardBy = { nodeId: string; name: string };

export type HeardEmitter = {
  kind: EmitterKind;
  mac: string;
  name: string | null;
  vendor: string | null;
  model: string | null;
  isRandomMac: boolean;
  isDrone: boolean;
  droneReason: DroneReason | null;
  freqHz: number | null;
  bwHz: number | null;
  security: string | null;
  serviceUuids: string[];
  manufacturerIds: number[];
  isLongRange: boolean;
  firstSeenT: number;
  lastSeenT: number;
  count: number;
  advertCount: number;
  lastRssiDb: number;
  bestRssiDb: number;
  bestAt: ObserverFix | null;
  heardBy: HeardBy[];
};

export type EmitterSort = "derniere" | "premiere" | "niveau" | "ecoutes";

export type EmitterQuery = {
  kind: EmitterKind | null;
  isDroneOnly: boolean;
  text: string;
  limit: number;
  sort: EmitterSort;
};

export type JournalStatus = { day: string; file: string; bytes: number; maxBytes: number; isFull: boolean };

export type ObservationsSummary = HeardCounts & { total: number; journal: JournalStatus };

export type ObservationsResponse = { summary: ObservationsSummary; matching: number; emitters: HeardEmitter[] };

export const EMITTER_SORTS: readonly EmitterSort[] = ["derniere", "premiere", "niveau", "ecoutes"];
export const DEFAULT_EMITTER_LIMIT = 500;
export const MAX_EMITTER_LIMIT = 5_000;

export function wifiChannel(freqHz: number | null): number | null {
  if (freqHz === null || !Number.isFinite(freqHz)) return null;
  const mhz = Math.round(freqHz / 1e6);
  if (mhz === 2484) return 14;
  const base = mhz >= 2412 && mhz <= 2472 ? 2407 : mhz >= 5160 && mhz <= 5885 ? 5000 : mhz >= 5955 && mhz <= 7115 ? 5950 : null;
  if (base === null || (mhz - base) % 5 !== 0) return null;
  return (mhz - base) / 5;
}

export function emitterQueryFrom(params: URLSearchParams): EmitterQuery {
  const kind = params.get("type");
  const sort = params.get("tri");
  const limit = Number(params.get("limit"));
  return {
    kind: kind === "wifi" || kind === "ble" ? kind : null,
    isDroneOnly: params.get("drones") === "1",
    text: (params.get("q") ?? "").trim().slice(0, 100),
    limit: Number.isInteger(limit) && limit > 0 ? Math.min(limit, MAX_EMITTER_LIMIT) : DEFAULT_EMITTER_LIMIT,
    sort: EMITTER_SORTS.find((candidate) => candidate === sort) ?? "derniere",
  };
}

export function emitterQueryParams(query: Partial<EmitterQuery>): URLSearchParams {
  const params = new URLSearchParams();
  if (query.kind) params.set("type", query.kind);
  if (query.isDroneOnly) params.set("drones", "1");
  if (query.text?.trim()) params.set("q", query.text.trim());
  if (query.limit) params.set("limit", String(query.limit));
  if (query.sort && query.sort !== "derniere") params.set("tri", query.sort);
  return params;
}
