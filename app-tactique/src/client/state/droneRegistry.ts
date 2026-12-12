import type { DetectionSource, DroneRecord } from "../../shared/protocol.ts";

export type DroneSort = "derniere" | "premiere" | "nom" | "etat";

export const SORT_LABELS: Record<DroneSort, string> = {
  derniere: "Dernière vue",
  premiere: "Première vue",
  nom: "Nom",
  etat: "État",
};

export type DroneFilter = { text: string; isActiveOnly: boolean; isSuspectOnly: boolean };

export const EMPTY_FILTER: DroneFilter = { text: "", isActiveOnly: false, isSuspectOnly: false };

export const SOURCE_SHORT: Record<DetectionSource, string> = {
  remoteid: "Remote ID",
  "wifi-ap": "Wi-Fi",
  "wifi-frame": "Wi-Fi",
  sdr: "SDR",
};

const byLastSeen = (a: DroneRecord, b: DroneRecord) => b.lastSeenT - a.lastSeenT;
const byFirstSeen = (a: DroneRecord, b: DroneRecord) => b.firstSeenT - a.firstSeenT;
const byName = (a: DroneRecord, b: DroneRecord) => a.name.localeCompare(b.name, "fr", { sensitivity: "base", numeric: true });
const byStatus = (a: DroneRecord, b: DroneRecord) => Number(a.status === "perdu") - Number(b.status === "perdu");

const COMPARATORS: Record<DroneSort, (a: DroneRecord, b: DroneRecord) => number> = {
  derniere: byLastSeen,
  premiere: byFirstSeen,
  nom: (a, b) => byName(a, b) || byLastSeen(a, b),
  etat: (a, b) => byStatus(a, b) || Number(b.isSuspect) - Number(a.isSuspect) || byLastSeen(a, b),
};

export function sortDrones(drones: readonly DroneRecord[], sort: DroneSort): DroneRecord[] {
  return [...drones].sort((a, b) => COMPARATORS[sort](a, b) || a.droneId.localeCompare(b.droneId));
}

function haystack(drone: DroneRecord): string {
  const { uasId, mac, ssid } = drone.identifiers;
  return [drone.name, drone.droneId, drone.protocolId, drone.vendor, drone.model, uasId, mac, ssid].filter(Boolean).join(" ").toLowerCase();
}

export function filterDrones(drones: readonly DroneRecord[], filter: DroneFilter): DroneRecord[] {
  const words = filter.text.toLowerCase().split(/\s+/).filter(Boolean);
  return drones.filter((drone) => {
    if (filter.isActiveOnly && drone.status !== "actif") return false;
    if (filter.isSuspectOnly && !drone.isSuspect) return false;
    if (words.length === 0) return true;
    const text = haystack(drone);
    return words.every((word) => text.includes(word));
  });
}

export function registryView(drones: readonly DroneRecord[], sort: DroneSort, filter: DroneFilter): DroneRecord[] {
  return sortDrones(filterDrones(drones, filter), sort);
}

export function sourceTags(drone: DroneRecord): string[] {
  return [...new Set(drone.sources.map((source) => SOURCE_SHORT[source]))];
}

export function identifierList(drone: DroneRecord): { label: string; value: string }[] {
  const { uasId, mac, ssid } = drone.identifiers;
  return [
    uasId ? { label: "N° de série", value: uasId } : null,
    mac ? { label: "MAC", value: mac } : null,
    ssid ? { label: "SSID", value: ssid } : null,
  ].filter((item): item is { label: string; value: string } => item !== null);
}

export type TimeSpan = { startT: number; endT: number };

export function sessionSpan(drones: readonly DroneRecord[], nowT: number): TimeSpan | null {
  if (drones.length === 0) return null;
  const startT = Math.min(...drones.map((drone) => drone.firstSeenT));
  const endT = Math.max(nowT, ...drones.map((drone) => drone.lastSeenT));
  return { startT, endT: Math.max(endT, startT + 60_000) };
}

export function spanFractions(drone: DroneRecord, span: TimeSpan): { left: number; width: number } {
  const total = span.endT - span.startT;
  const left = Math.min(1, Math.max(0, (drone.firstSeenT - span.startT) / total));
  const right = Math.min(1, Math.max(left, (drone.lastSeenT - span.startT) / total));
  return { left, width: Math.max(0.006, right - left) };
}
