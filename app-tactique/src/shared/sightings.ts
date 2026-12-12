import type { BleSighting, SightingsMessage, WifiSighting } from "./protocol.ts";

export const SIGHTINGS_LIMITS = {
  entriesPerList: 200,
  macLength: 64,
  nameLength: 64,
  securityLength: 32,
  uuidLength: 40,
  idsPerEntry: 16,
} as const;

type Raw = Record<string, unknown>;

export function cleanSightings(raw: Raw): SightingsMessage {
  return {
    type: "sightings",
    nodeId: raw.nodeId as string,
    t: raw.t as number,
    wifi: cleanList(raw.wifi, cleanWifi),
    ble: cleanList(raw.ble, cleanBle),
  };
}

function cleanList<T>(value: unknown, clean: (entry: Raw) => T | null): T[] {
  if (!Array.isArray(value)) return [];
  const kept: T[] = [];
  for (const entry of value) {
    if (kept.length >= SIGHTINGS_LIMITS.entriesPerList) break;
    const cleaned = isRecord(entry) ? clean(entry) : null;
    if (cleaned) kept.push(cleaned);
  }
  return kept;
}

function cleanWifi(entry: Raw): WifiSighting | null {
  const mac = cleanMac(entry.mac);
  if (!mac || !isFiniteNumber(entry.freqHz) || !isFiniteNumber(entry.rssiDb)) return null;
  return {
    mac,
    ssid: boundedText(entry.ssid, SIGHTINGS_LIMITS.nameLength),
    freqHz: entry.freqHz,
    ...(isFiniteNumber(entry.bwHz) ? { bwHz: entry.bwHz } : {}),
    rssiDb: entry.rssiDb,
    security: boundedText(entry.security, SIGHTINGS_LIMITS.securityLength),
    isDrone: entry.isDrone === true,
  };
}

function cleanBle(entry: Raw): BleSighting | null {
  const mac = cleanMac(entry.mac);
  if (!mac || !isFiniteNumber(entry.rssiDb)) return null;
  return {
    mac,
    name: boundedText(entry.name, SIGHTINGS_LIMITS.nameLength),
    rssiDb: entry.rssiDb,
    count: isFiniteNumber(entry.count) && entry.count >= 0 ? Math.round(entry.count) : 1,
    serviceUuids: stringList(entry.serviceUuids),
    manufacturerIds: companyIds(entry.manufacturerIds),
    isRemoteId: entry.isRemoteId === true,
    isLongRange: entry.isLongRange === true,
  };
}

function cleanMac(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const mac = value.trim().toLowerCase();
  return mac.length > 0 && mac.length <= SIGHTINGS_LIMITS.macLength ? mac : null;
}

function boundedText(value: unknown, length: number): string | null {
  if (typeof value !== "string") return null;
  const text = value.replace(/[\u0000-\u001f\u007f]/g, "").trim();
  return text.length > 0 ? text.slice(0, length) : null;
}

function stringList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value
    .map((item) => boundedText(item, SIGHTINGS_LIMITS.uuidLength)?.toLowerCase() ?? null)
    .filter((item): item is string => item !== null)
    .slice(0, SIGHTINGS_LIMITS.idsPerEntry);
}

function companyIds(value: unknown): number[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is number => Number.isInteger(item) && item >= 0 && item <= 0xffff).slice(0, SIGHTINGS_LIMITS.idsPerEntry);
}

function isRecord(value: unknown): value is Raw {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}
