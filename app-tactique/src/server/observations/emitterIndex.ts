import type { BleSighting, HeardCounts, SightingsMessage, WifiSighting } from "../../shared/protocol.ts";
import type { EmitterKind, EmitterQuery, EmitterSort, HeardEmitter, ObserverFix } from "../../shared/observations.ts";
import { droneBases, isLocallyAdministered, type DroneBases } from "../drones/droneBases.ts";

export const MAX_EMITTERS = 5_000;
const MAX_HEARD_BY = 16;

export type Observer = { nodeId: string; name: string; pose: { lat: number; lon: number; accM?: number | null } | null; receivedAt: number };

type Heard = {
  kind: EmitterKind;
  mac: string;
  name: string | null;
  rssiDb: number;
  isAgentDrone: boolean;
  isRemoteId: boolean;
  freqHz: number | null;
  bwHz: number | null;
  security: string | null;
  serviceUuids: string[];
  manufacturerIds: number[];
  isLongRange: boolean;
  adverts: number;
};

const COMPARATORS: Record<EmitterSort, (a: HeardEmitter, b: HeardEmitter) => number> = {
  derniere: (a, b) => b.lastSeenT - a.lastSeenT,
  premiere: (a, b) => b.firstSeenT - a.firstSeenT,
  niveau: (a, b) => b.bestRssiDb - a.bestRssiDb,
  ecoutes: (a, b) => b.count - a.count,
};

export class EmitterIndex {
  private readonly emitters = new Map<string, HeardEmitter>();
  private readonly capacity: number;
  private readonly bases: DroneBases;

  constructor(options: { capacity?: number; bases?: DroneBases } = {}) {
    this.capacity = options.capacity ?? MAX_EMITTERS;
    this.bases = options.bases ?? droneBases;
  }

  get size(): number {
    return this.emitters.size;
  }

  add(message: SightingsMessage, observer: Observer): void {
    for (const entry of message.wifi ?? []) this.note(fromWifi(entry), observer);
    for (const entry of message.ble ?? []) this.note(fromBle(entry), observer);
  }

  get(kind: EmitterKind, mac: string): HeardEmitter | undefined {
    return this.emitters.get(keyOf(kind, mac.toLowerCase()));
  }

  counts(): HeardCounts {
    const counts: HeardCounts = { wifi: 0, ble: 0, drones: 0 };
    for (const emitter of this.emitters.values()) {
      counts[emitter.kind] += 1;
      if (emitter.isDrone) counts.drones += 1;
    }
    return counts;
  }

  query(query: EmitterQuery): { matching: number; emitters: HeardEmitter[] } {
    const words = query.text.toLowerCase().split(/\s+/).filter(Boolean);
    const matching = [...this.emitters.values()].filter((emitter) => {
      if (query.kind && emitter.kind !== query.kind) return false;
      if (query.isDroneOnly && !emitter.isDrone) return false;
      if (words.length === 0) return true;
      const haystack = [emitter.name, emitter.mac, emitter.vendor, emitter.model].filter(Boolean).join(" ").toLowerCase();
      return words.every((word) => haystack.includes(word));
    });
    const sorted = matching.sort((a, b) => COMPARATORS[query.sort](a, b) || b.lastSeenT - a.lastSeenT || a.mac.localeCompare(b.mac));
    return { matching: matching.length, emitters: sorted.slice(0, query.limit) };
  }

  clear(): number {
    const count = this.emitters.size;
    this.emitters.clear();
    return count;
  }

  private note(heard: Heard, observer: Observer): void {
    const key = keyOf(heard.kind, heard.mac);
    const existing = this.emitters.get(key);
    const emitter = existing ?? this.create(heard, observer.receivedAt);
    if (existing) this.emitters.delete(key);
    this.update(emitter, heard, observer);
    this.emitters.set(key, emitter);
    while (this.emitters.size > this.capacity) {
      const oldest = this.emitters.keys().next().value;
      if (oldest === undefined) break;
      this.emitters.delete(oldest);
    }
  }

  private create(heard: Heard, at: number): HeardEmitter {
    return {
      kind: heard.kind,
      mac: heard.mac,
      name: null,
      vendor: null,
      model: null,
      isRandomMac: isLocallyAdministered(heard.mac),
      isDrone: false,
      droneReason: null,
      freqHz: null,
      bwHz: null,
      security: null,
      serviceUuids: [],
      manufacturerIds: [],
      isLongRange: false,
      firstSeenT: at,
      lastSeenT: at,
      count: 0,
      advertCount: 0,
      lastRssiDb: heard.rssiDb,
      bestRssiDb: heard.rssiDb,
      bestAt: null,
      heardBy: [],
    };
  }

  private update(emitter: HeardEmitter, heard: Heard, observer: Observer): void {
    const isRenamed = heard.name !== null && heard.name !== emitter.name;
    emitter.lastSeenT = Math.max(emitter.lastSeenT, observer.receivedAt);
    emitter.count += 1;
    emitter.advertCount += heard.adverts;
    emitter.lastRssiDb = heard.rssiDb;
    if (heard.name !== null) emitter.name = heard.name;
    if (heard.freqHz !== null) emitter.freqHz = heard.freqHz;
    if (heard.bwHz !== null) emitter.bwHz = heard.bwHz;
    if (heard.security !== null) emitter.security = heard.security;
    emitter.serviceUuids = union(emitter.serviceUuids, heard.serviceUuids);
    emitter.manufacturerIds = union(emitter.manufacturerIds, heard.manufacturerIds);
    emitter.isLongRange ||= heard.isLongRange;
    const isStrongest = emitter.count === 1 || heard.rssiDb > emitter.bestRssiDb || (heard.rssiDb === emitter.bestRssiDb && emitter.bestAt === null);
    if (isStrongest) {
      emitter.bestRssiDb = heard.rssiDb;
      emitter.bestAt = fixOf(observer);
    }
    noteObserver(emitter, observer);
    if (emitter.count === 1 || isRenamed) this.identify(emitter);
    this.markDrone(emitter, heard);
  }

  private identify(emitter: HeardEmitter): void {
    const network = emitter.kind === "wifi" ? this.bases.byNetwork(emitter.name, emitter.mac) : null;
    const prefix = this.bases.byMac(emitter.mac);
    const identity = network ?? prefix;
    emitter.vendor = identity?.vendor ?? null;
    emitter.model = network?.model ?? null;
    if (emitter.droneReason === "agent" || emitter.droneReason === "remote-id") return;
    emitter.droneReason = network ? "reseau" : prefix ? "prefixe-mac" : null;
    emitter.isDrone = emitter.droneReason !== null;
  }

  private markDrone(emitter: HeardEmitter, heard: Heard): void {
    if (heard.isRemoteId) emitter.droneReason = "remote-id";
    else if (heard.isAgentDrone && emitter.droneReason !== "remote-id") emitter.droneReason = "agent";
    emitter.isDrone ||= heard.isRemoteId || heard.isAgentDrone;
  }
}

function keyOf(kind: EmitterKind, mac: string): string {
  return `${kind}|${mac}`;
}

function fromWifi(entry: WifiSighting): Heard {
  return {
    kind: "wifi",
    mac: entry.mac.toLowerCase(),
    name: entry.ssid ?? null,
    rssiDb: entry.rssiDb,
    isAgentDrone: entry.isDrone === true,
    isRemoteId: false,
    freqHz: entry.freqHz,
    bwHz: entry.bwHz ?? null,
    security: entry.security ?? null,
    serviceUuids: [],
    manufacturerIds: [],
    isLongRange: false,
    adverts: 1,
  };
}

function fromBle(entry: BleSighting): Heard {
  return {
    kind: "ble",
    mac: entry.mac.toLowerCase(),
    name: entry.name ?? null,
    rssiDb: entry.rssiDb,
    isAgentDrone: false,
    isRemoteId: entry.isRemoteId === true,
    freqHz: null,
    bwHz: null,
    security: null,
    serviceUuids: entry.serviceUuids ?? [],
    manufacturerIds: entry.manufacturerIds ?? [],
    isLongRange: entry.isLongRange === true,
    adverts: entry.count ?? 1,
  };
}

function fixOf(observer: Observer): ObserverFix | null {
  const pose = observer.pose;
  if (!pose || !Number.isFinite(pose.lat) || !Number.isFinite(pose.lon)) return null;
  return { nodeId: observer.nodeId, lat: pose.lat, lon: pose.lon, accM: pose.accM ?? null, t: observer.receivedAt };
}

function noteObserver(emitter: HeardEmitter, observer: Observer): void {
  const known = emitter.heardBy.find((item) => item.nodeId === observer.nodeId);
  if (known) {
    known.name = observer.name;
    return;
  }
  emitter.heardBy.push({ nodeId: observer.nodeId, name: observer.name });
  if (emitter.heardBy.length > MAX_HEARD_BY) emitter.heardBy.shift();
}

function union<T>(current: T[], added: T[]): T[] {
  if (added.every((item) => current.includes(item))) return current;
  return [...new Set([...current, ...added])].slice(0, 32);
}

