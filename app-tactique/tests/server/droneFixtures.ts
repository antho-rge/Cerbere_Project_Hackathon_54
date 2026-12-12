import type { AnnouncedDrone, TrackState } from "../../src/shared/protocol.ts";
import { offset } from "./harness.ts";

export function bandTrack(trackId: string, signature: TrackState["signature"], freqHz: number, east: number, north: number, cep90M = 150): TrackState {
  const at = offset(east, north);
  return {
    trackId,
    freqHz,
    signature,
    confirmedBy: ["sdr-1", "sdr-2"],
    estimate: { lat: at.lat, lon: at.lon, cep50M: Math.round(cep90M / 2), cep90M },
    heatmap: null,
    status: "confirmed",
    detectedBy: ["sdr-1", "sdr-2"],
    firstSeenT: 0,
  };
}

export function macTrack(trackId: string, mac: string, uasId: string | null, east: number, north: number, extra: Partial<TrackState> = {}): TrackState {
  return { ...bandTrack(trackId, "unknown", 2_440_000_000, east, north, 200), mac, uasId, source: "remoteid", label: uasId, detectedBy: ["tel-1"], ...extra };
}

export function announcement(uasId: string, mac: string, east: number, north: number, extra: Partial<AnnouncedDrone> = {}): AnnouncedDrone {
  const at = offset(east, north);
  return {
    uasId,
    transports: ["ble4"],
    mac,
    drone: { lat: at.lat, lon: at.lon, altM: 420, heightM: 40, speedMs: 3, trackDeg: 90 },
    pilot: { ...offset(east - 100, north - 50), source: "live" },
    operatorId: null,
    selfId: null,
    seenBy: [{ nodeId: "tel-1", rssiDb: -70, ageMs: 200 }],
    firstSeenT: 0,
    lastSeenMs: 200,
    trail: [],
    trackId: null,
    gapM: null,
    isSuspect: false,
    verdict: "cohérent",
    ...extra,
  };
}

export const DJI_UAS_ID = "1581F5FJD0000000001X";
export const DJI_MAC = "60:60:1f:00:00:01";
