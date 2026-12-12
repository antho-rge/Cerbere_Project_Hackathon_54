import { distanceM } from "../../shared/geo.ts";
import type { NodeState, StateMessage, TrackState } from "../../shared/protocol.ts";
import { trackTitle } from "../map/trackPrecision.ts";

export type OverviewCounts = { active: number; confirmed: number; identified: number; stationsOnline: number; stationsTotal: number };

const STATION_LOST_MS = 15_000;

export function isConfirmed(track: TrackState): boolean {
  return track.status === "confirmed" || (track.status === undefined && track.confirmedBy.length >= 2);
}

export function isStation(node: NodeState): boolean {
  return node.kind !== "ui";
}

export function isStationOnline(node: NodeState): boolean {
  return node.online !== false && node.lastSeenMs <= STATION_LOST_MS;
}

export function overviewCounts(state: StateMessage | null): OverviewCounts {
  const tracks = (state?.tracks ?? []).filter((track) => track.status !== "lost");
  const drones = state?.drones;
  const activeDrones = drones?.filter((drone) => drone.status === "actif") ?? null;
  const stations = (state?.nodes ?? []).filter(isStation);
  const identifiedTracks = tracks.filter((track) => track.model || track.vendor).length;
  return {
    active: activeDrones ? Math.max(activeDrones.length, 0) : tracks.length,
    confirmed: tracks.filter(isConfirmed).length,
    identified: activeDrones ? activeDrones.filter((drone) => drone.model || drone.vendor).length : identifiedTracks,
    stationsOnline: stations.filter(isStationOnline).length,
    stationsTotal: stations.length,
  };
}

export type AlertKind = "nouveau" | "approche";

export type TacticalAlert = { id: string; t: number; kind: AlertKind; text: string; trackId: string | null; droneId: string | null };

export type AlertMemory = { isPrimed: boolean; seenDrones: Set<string>; seenTracks: Set<string>; closeTracks: Set<string> };

export const APPROACH_M = 300;
const APPROACH_RELEASE_M = 420;

export function emptyAlertMemory(): AlertMemory {
  return { isPrimed: false, seenDrones: new Set(), seenTracks: new Set(), closeTracks: new Set() };
}

type Nearest = { name: string; distance: number };

function nearestStation(track: TrackState, nodes: readonly NodeState[]): Nearest | null {
  const estimate = track.estimate;
  if (!estimate) return null;
  let best: Nearest | null = null;
  for (const node of nodes) {
    if (!isStation(node) || node.lat === null || node.lon === null || !isStationOnline(node)) continue;
    const distance = distanceM(estimate.lat, estimate.lon, node.lat, node.lon);
    if (!best || distance < best.distance) best = { name: node.name, distance };
  }
  return best;
}

function roundedDistance(meters: number): string {
  return meters >= 100 ? `${Math.round(meters / 10) * 10} m` : `${Math.round(meters)} m`;
}

export function detectAlerts(memory: AlertMemory, state: StateMessage): TacticalAlert[] {
  const alerts: TacticalAlert[] = [];
  const isPrimed = memory.isPrimed;
  const tracks = state.tracks.filter((track) => track.status !== "lost");
  const drones = state.drones;
  if (drones) {
    for (const drone of drones) {
      if (memory.seenDrones.has(drone.droneId)) continue;
      memory.seenDrones.add(drone.droneId);
      if (isPrimed && drone.status === "actif") {
        alerts.push({ id: `nouveau-${drone.droneId}`, t: state.t, kind: "nouveau", text: `Nouveau drone : ${drone.name || drone.droneId}`, trackId: drone.trackIds[0] ?? null, droneId: drone.droneId });
      }
    }
  }
  for (const track of tracks) {
    if (!isConfirmed(track) || memory.seenTracks.has(track.trackId)) continue;
    memory.seenTracks.add(track.trackId);
    const isKnownDrone = drones?.some((drone) => drone.trackIds.includes(track.trackId)) ?? false;
    if (isPrimed && !drones && !isKnownDrone) {
      alerts.push({ id: `nouveau-${track.trackId}`, t: state.t, kind: "nouveau", text: `Nouvelle piste confirmée : ${trackTitle(track)}`, trackId: track.trackId, droneId: null });
    }
  }
  for (const track of tracks) {
    const nearest = nearestStation(track, state.nodes);
    const cep = track.estimate?.cep50M ?? Infinity;
    if (!nearest) continue;
    const wasClose = memory.closeTracks.has(track.trackId);
    if (!wasClose && nearest.distance < APPROACH_M && cep < APPROACH_M) {
      memory.closeTracks.add(track.trackId);
      if (isPrimed) {
        alerts.push({ id: `approche-${track.trackId}-${state.t}`, t: state.t, kind: "approche", text: `${trackTitle(track)} s'approche : ${roundedDistance(nearest.distance)} de ${nearest.name}`, trackId: track.trackId, droneId: null });
      }
    } else if (wasClose && nearest.distance > APPROACH_RELEASE_M) {
      memory.closeTracks.delete(track.trackId);
    }
  }
  memory.isPrimed = true;
  return alerts;
}
