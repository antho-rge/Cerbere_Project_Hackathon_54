import { identityLabel } from "../../shared/droneIdentity.ts";
import type { Feature } from "geojson";
import type { AnnouncedDrone, TrackState } from "../../shared/protocol.ts";
import { formatDistance } from "../ui/format.ts";
import { feature } from "./geometry.ts";

export type AnnouncedLink = {
  drone: AnnouncedDrone;
  measured: { lat: number; lon: number } | null;
};

export function linkAnnounced(announced: AnnouncedDrone[], tracks: TrackState[]): AnnouncedLink[] {
  const byId = new Map(tracks.map((track) => [track.trackId, track]));
  return announced.map((drone) => {
    const estimate = drone.trackId ? byId.get(drone.trackId)?.estimate ?? null : null;
    return { drone, measured: estimate ? { lat: estimate.lat, lon: estimate.lon } : null };
  });
}

export function isAnnouncedInView(drone: AnnouncedDrone, focusUasId: string | null | undefined): boolean {
  return focusUasId === undefined || drone.uasId === focusUasId;
}

export function announcedFeatures(links: AnnouncedLink[], focusUasId?: string | null): Feature[] {
  const features: Feature[] = [];
  for (const { drone, measured } of links) {
    const position = drone.drone;
    const isInView = isAnnouncedInView(drone, focusUasId);
    if (isInView && drone.trail.length > 1) features.push(feature({ type: "LineString", coordinates: drone.trail }, { role: "traine" }));
    if (isInView && position && drone.pilot) {
      features.push(feature({ type: "LineString", coordinates: [[drone.pilot.lon, drone.pilot.lat], [position.lon, position.lat]] }, { role: "pilote" }));
    }
    if (position && measured && (isInView || drone.isSuspect)) {
      features.push(
        feature({ type: "LineString", coordinates: [[position.lon, position.lat], [measured.lon, measured.lat]] }, { role: "ecart", isSuspect: drone.isSuspect }),
      );
    }
  }
  return features;
}

export function midpoint(a: { lat: number; lon: number }, b: { lat: number; lon: number }): [number, number] {
  return [(a.lon + b.lon) / 2, (a.lat + b.lat) / 2];
}

export function flightText(drone: AnnouncedDrone): string {
  const position = drone.drone;
  if (!position) return "sans position";
  const parts: string[] = [];
  if (position.heightM !== null) parts.push(`h ${Math.round(position.heightM)} m`);
  else if (position.altM !== null) parts.push(`alt ${Math.round(position.altM)} m`);
  if (position.speedMs !== null) parts.push(`${position.speedMs.toFixed(1).replace(".", ",")} m/s`);
  return parts.join("  ") || "hauteur et vitesse inconnues";
}

export function gapText(drone: AnnouncedDrone): string {
  if (drone.gapM === null) return drone.trackId ? "écart inconnu" : "pas de piste mesurée";
  return `écart ${formatDistance(drone.gapM)}`;
}

export function shortUasId(uasId: string): string {
  return uasId.length > 14 ? `${uasId.slice(0, 6)}…${uasId.slice(-6)}` : uasId;
}

export function aircraftText(drone: AnnouncedDrone): string | null {
  return identityLabel({ vendor: drone.vendor ?? null, model: drone.model ?? null });
}
