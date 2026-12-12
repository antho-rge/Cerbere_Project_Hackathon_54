import { distanceM } from "../../shared/geo.ts";
import type { TrackState } from "../../shared/protocol.ts";
import type { EventLog } from "../events.ts";

export const APPROACH_THRESHOLDS_M = [500, 250, 100] as const;
export const APPROACH_REARM_FACTOR = 1.3;
export const APPROACH_SPEED_MS = -2;
export const APPROACH_SPEED_RELEASE_MS = 0;
const ESTIMATE_TRUST_SHARE = 0.5;

export type StationLookup = { name(nodeId: string): string; position(nodeId: string): { lat: number; lon: number } | null; all(): string[] };

type Closest = { nodeId: string; distanceM: number };

type Memory = { identity: string | null; crossed: Set<number>; isPrimed: boolean; isClosing: boolean };

export class TrackWatcher {
  private readonly memory = new Map<string, Memory>();
  private readonly events: EventLog;

  constructor(events: EventLog) {
    this.events = events;
  }

  observe(tracks: TrackState[], stations: StationLookup): void {
    const alive = new Set(tracks.map((track) => track.trackId));
    for (const trackId of this.memory.keys()) if (!alive.has(trackId)) this.memory.delete(trackId);
    for (const track of tracks) {
      if (track.status === "lost") continue;
      const memory = this.memoryOf(track.trackId);
      this.watchIdentity(track, memory);
      this.watchDistance(track, memory, stations);
      this.watchClosing(track, memory, stations);
    }
  }

  reset(): void {
    this.memory.clear();
  }

  private memoryOf(trackId: string): Memory {
    const existing = this.memory.get(trackId);
    if (existing) return existing;
    const memory: Memory = { identity: null, crossed: new Set(), isPrimed: false, isClosing: false };
    this.memory.set(trackId, memory);
    return memory;
  }

  private watchIdentity(track: TrackState, memory: Memory): void {
    const identity = [track.vendor, track.model].filter(Boolean).join(" ") || null;
    if (!identity || identity === memory.identity) return;
    memory.identity = identity;
    const via = track.positionSource === "annoncée" && track.announcedUasId ? ` (par le Remote ID ${track.announcedUasId})` : "";
    this.events.add("detection", `Piste ${track.trackId} : modèle identifié ${identity}${via}`, { kind: "model-identified", trackId: track.trackId });
  }

  private watchDistance(track: TrackState, memory: Memory, stations: StationLookup): void {
    const closest = closestStation(track, stations);
    if (!closest) return;
    if (!memory.isPrimed) {
      memory.isPrimed = true;
      for (const threshold of APPROACH_THRESHOLDS_M) if (closest.distanceM <= threshold) memory.crossed.add(threshold);
      return;
    }
    for (const threshold of APPROACH_THRESHOLDS_M) {
      if (memory.crossed.has(threshold) && closest.distanceM > threshold * APPROACH_REARM_FACTOR) memory.crossed.delete(threshold);
    }
    const crossed = APPROACH_THRESHOLDS_M.filter((threshold) => closest.distanceM <= threshold && !memory.crossed.has(threshold));
    if (crossed.length === 0) return;
    for (const threshold of crossed) memory.crossed.add(threshold);
    const threshold = Math.min(...crossed);
    this.events.add(
      threshold <= 100 ? "alert" : "warning",
      `Piste ${track.trackId} à ${Math.round(closest.distanceM)} m de ${stations.name(closest.nodeId)} (sous ${threshold} m)`,
      { kind: "target-approaching", trackId: track.trackId, nodeId: closest.nodeId },
    );
  }

  private watchClosing(track: TrackState, memory: Memory, stations: StationLookup): void {
    const speeds = (track.reports ?? []).filter((report) => typeof report.radialSpeedMs === "number");
    if (speeds.length === 0) return;
    const fastest = speeds.reduce((best, report) => (report.radialSpeedMs! < best.radialSpeedMs! ? report : best));
    if (memory.isClosing && fastest.radialSpeedMs! >= APPROACH_SPEED_RELEASE_MS) memory.isClosing = false;
    if (memory.isClosing || fastest.radialSpeedMs! > APPROACH_SPEED_MS) return;
    memory.isClosing = true;
    this.events.add("warning", `Piste ${track.trackId} se rapproche de ${stations.name(fastest.nodeId)} à ${Math.abs(Math.round(fastest.radialSpeedMs!))} m/s`, {
      kind: "target-approaching",
      trackId: track.trackId,
      nodeId: fastest.nodeId,
    });
  }
}

export function closestStation(track: TrackState, stations: StationLookup): Closest | null {
  const candidates: Closest[] = [];
  for (const report of track.reports ?? []) {
    if (report.rangeM !== null) candidates.push({ nodeId: report.nodeId, distanceM: report.rangeM });
  }
  const estimate = track.estimate;
  if (estimate) {
    for (const nodeId of stations.all()) {
      const position = stations.position(nodeId);
      if (!position) continue;
      const distance = distanceM(position.lat, position.lon, estimate.lat, estimate.lon);
      const isTrusted = track.positionSource === "annoncée" || estimate.cep50M <= distance * ESTIMATE_TRUST_SHARE;
      if (isTrusted) candidates.push({ nodeId, distanceM: distance });
    }
  }
  return candidates.sort((a, b) => a.distanceM - b.distanceM)[0] ?? null;
}
