import { isWifiFrequency } from "../shared/bands.ts";
import { distanceM } from "../shared/geo.ts";
import type { AnnouncedDrone, AnnouncedPosition, AnnouncedVerdict, RemoteIdMessage, RemoteIdPilot, TrackState } from "../shared/protocol.ts";
import { mergeIdentity, type DroneIdentity } from "../shared/droneIdentity.ts";
import { droneBases } from "./drones/droneBases.ts";
import type { EventLog } from "./events.ts";
import { normalizeMac } from "./identifiedTracks.ts";
import type { NodeRecord } from "./registry.ts";

export const ANNOUNCEMENT_EXPIRY_MS = 30_000;
export const SUSPECT_AFTER_MS = 5_000;
export const CREDIBLE_SHARE = 0.95;
export const MIN_SUSPECT_GAP_M = 200;
export const VERIFIABLE_MAX_CEP90_M = 350;
const TRAIL_LENGTH = 60;
const TRAIL_STEP_M = 3;
const NEAREST_GATE_M = 1_000;
const NEAREST_GATE_CEP_FACTOR = 3;
const FIVE_GHZ_LOW_HZ = 5_150_000_000;
const FIVE_GHZ_HIGH_HZ = 5_895_000_000;

export type MeasuredTrack = { state: TrackState; credibleLevelAt(lat: number, lon: number): number | null };

type Sighting = { rssiDb: number; at: number };

type Announcement = {
  uasId: string;
  transports: Set<string>;
  macs: Set<string>;
  mac: string | null;
  drone: AnnouncedPosition | null;
  pilot: { lat: number; lon: number; source: string | null } | null;
  operatorId: string | null;
  selfId: string | null;
  sightings: Map<string, Sighting>;
  firstSeenT: number;
  lastSeenAt: number;
  trail: [number, number][];
  trackId: string | null;
  gapM: number | null;
  isSuspect: boolean;
  isVerifiable: boolean;
  outsideSince: number | null;
  insideSince: number | null;
  isSimulated: boolean;
  linkedIdentity: DroneIdentity | null;
};

export class AnnouncementBoard {
  private readonly events: EventLog;
  private readonly now: () => number;
  private readonly announcements = new Map<string, Announcement>();

  constructor(events: EventLog, now: () => number) {
    this.events = events;
    this.now = now;
  }

  onRemoteId(message: RemoteIdMessage, record: NodeRecord, at: number): void {
    const mac = normalizeMac(message.mac);
    const key = message.uasId?.trim() || mac;
    if (!key) return;
    const existing = this.announcements.get(key);
    const announcement = existing ?? this.create(key, at, record);
    announcement.transports.add(message.transport);
    if (mac) announcement.macs.add(mac);
    announcement.mac ??= mac;
    announcement.lastSeenAt = Math.max(announcement.lastSeenAt, at);
    announcement.sightings.set(record.nodeId, { rssiDb: message.rssiDb + (record.caps.calDbm ?? 0), at });
    announcement.operatorId = message.operatorId ?? announcement.operatorId;
    announcement.selfId = message.selfId ?? announcement.selfId;
    const drone = announcedPosition(message);
    if (drone) {
      announcement.drone = drone;
      extendTrail(announcement.trail, drone);
    }
    const pilot = pilotPosition(message.pilot);
    if (pilot) announcement.pilot = pilot;
    if (!existing) {
      this.announcements.set(key, announcement);
      const where = drone ? "position annoncée" : "sans position";
      this.events.add("detection", `Remote ID ${key} : drone qui s'annonce (${where}), capté par ${record.name} en ${message.transport}`, {
        kind: "remoteid-new",
        nodeId: record.nodeId,
      });
    }
  }

  step(measured: MeasuredTrack[]): void {
    const now = this.now();
    for (const [key, announcement] of this.announcements) {
      if (now - announcement.lastSeenAt > ANNOUNCEMENT_EXPIRY_MS) {
        this.announcements.delete(key);
        this.events.add("info", `Remote ID ${key} silencieux depuis 30 s, retiré de la carte`, { kind: "remoteid-expired", trackId: announcement.trackId });
        continue;
      }
      this.associate(announcement, measured, now);
    }
  }

  state(): AnnouncedDrone[] {
    const now = this.now();
    return [...this.announcements.values()].map((announcement) => {
      const identity = mergeIdentity(announcement.linkedIdentity, droneBases.bySerial(announcement.uasId));
      return {
        uasId: announcement.uasId,
        transports: [...announcement.transports],
        mac: announcement.mac,
        drone: announcement.drone,
        pilot: announcement.pilot,
        operatorId: announcement.operatorId,
        selfId: announcement.selfId,
        seenBy: [...announcement.sightings.entries()]
          .map(([nodeId, sighting]) => ({ nodeId, rssiDb: sighting.rssiDb, ageMs: Math.max(0, now - sighting.at) }))
          .filter((sighting) => sighting.ageMs <= ANNOUNCEMENT_EXPIRY_MS)
          .sort((a, b) => b.rssiDb - a.rssiDb),
        firstSeenT: announcement.firstSeenT,
        lastSeenMs: Math.max(0, now - announcement.lastSeenAt),
        trail: [...announcement.trail],
        trackId: announcement.trackId,
        gapM: announcement.gapM,
        isSuspect: announcement.isSuspect,
        isSimulated: announcement.isSimulated,
        verdict: verdictOf(announcement),
        vendor: identity?.vendor ?? null,
        model: identity?.model ?? null,
      };
    });
  }

  reset(): void {
    this.announcements.clear();
  }

  private create(key: string, at: number, record: NodeRecord): Announcement {
    return {
      uasId: key,
      transports: new Set(),
      macs: new Set(),
      mac: null,
      drone: null,
      pilot: null,
      operatorId: null,
      selfId: null,
      sightings: new Map(),
      firstSeenT: at,
      lastSeenAt: at,
      trail: [],
      trackId: null,
      gapM: null,
      isSuspect: false,
      isVerifiable: false,
      outsideSince: null,
      insideSince: null,
      isSimulated: record.link?.origin === "sim",
      linkedIdentity: null,
    };
  }

  private associate(announcement: Announcement, measured: MeasuredTrack[], now: number): void {
    const match = this.bestMatch(announcement, measured);
    announcement.trackId = match?.state.trackId ?? null;
    announcement.linkedIdentity = match && isSameDrone(announcement, match.state) ? { vendor: match.state.vendor ?? null, model: match.state.model ?? null } : null;
    const estimate = match?.state.estimate ?? null;
    const drone = announcement.drone;
    if (!match || !estimate || !drone) {
      announcement.gapM = null;
      announcement.outsideSince = null;
      announcement.isVerifiable = false;
      return;
    }
    announcement.isVerifiable = estimate.cep90M <= VERIFIABLE_MAX_CEP90_M;
    const gapM = distanceM(drone.lat, drone.lon, estimate.lat, estimate.lon);
    announcement.gapM = Math.round(gapM);
    const level = match.credibleLevelAt(drone.lat, drone.lon);
    const isOutside = gapM > MIN_SUSPECT_GAP_M && (level === null ? gapM > estimate.cep90M : level > CREDIBLE_SHARE);
    if (isOutside) {
      announcement.insideSince = null;
      announcement.outsideSince ??= now;
      if (!announcement.isSuspect && now - announcement.outsideSince >= SUSPECT_AFTER_MS) {
        announcement.isSuspect = true;
        this.events.add(
          "alert",
          `Remote ID ${announcement.uasId} SUSPECT : position annoncée à ${announcement.gapM} m de la position mesurée, hors de la zone à 95 % de la piste ${match.state.trackId} (CEP90 ${estimate.cep90M} m)`,
          { kind: "remoteid-suspect", trackId: match.state.trackId },
        );
      }
      return;
    }
    announcement.outsideSince = null;
    announcement.insideSince ??= now;
    if (announcement.isSuspect && now - announcement.insideSince >= SUSPECT_AFTER_MS) {
      announcement.isSuspect = false;
      this.events.add("info", `Remote ID ${announcement.uasId} : position annoncée de nouveau cohérente avec la mesure`, { kind: "remoteid-coherent", trackId: match.state.trackId });
    }
  }

  private bestMatch(announcement: Announcement, measured: MeasuredTrack[]): MeasuredTrack | null {
    const live = measured.filter((track) => track.state.status !== "lost");
    const identified = live.filter((track) => isSameDrone(announcement, track.state));
    const located = identified.find((track) => track.state.estimate !== null);
    if (located) return located;
    const nearest = this.nearestCoherent(announcement, live);
    return nearest ?? identified[0] ?? null;
  }

  private nearestCoherent(announcement: Announcement, live: MeasuredTrack[]): MeasuredTrack | null {
    const drone = announcement.drone;
    if (!drone) return null;
    const scored = live
      .filter((track) => !track.state.mac && !track.state.uasId && track.state.estimate && isDroneLinkFrequency(track.state.freqHz))
      .map((track) => {
        const estimate = track.state.estimate!;
        const distance = distanceM(drone.lat, drone.lon, estimate.lat, estimate.lon);
        const gate = Math.max(NEAREST_GATE_M, NEAREST_GATE_CEP_FACTOR * estimate.cep90M);
        return { track, distance, gate };
      })
      .filter((candidate) => candidate.distance <= candidate.gate)
      .sort((a, b) => a.distance - b.distance);
    return scored[0]?.track ?? null;
  }
}

function isSameDrone(announcement: Announcement, track: TrackState): boolean {
  return (track.mac !== null && track.mac !== undefined && announcement.macs.has(track.mac)) || track.uasId === announcement.uasId;
}

function verdictOf(announcement: Announcement): AnnouncedVerdict {
  if (announcement.isSuspect) return "suspect";
  return announcement.isVerifiable ? "cohérent" : "non vérifiable";
}

function isDroneLinkFrequency(freqHz: number): boolean {
  return isWifiFrequency(freqHz) || (freqHz >= FIVE_GHZ_LOW_HZ && freqHz <= FIVE_GHZ_HIGH_HZ);
}

function isValidCoordinate(lat: number | null | undefined, lon: number | null | undefined): boolean {
  if (typeof lat !== "number" || typeof lon !== "number" || !Number.isFinite(lat) || !Number.isFinite(lon)) return false;
  if (lat === 0 && lon === 0) return false;
  return Math.abs(lat) <= 90 && Math.abs(lon) <= 180;
}

function announcedPosition(message: RemoteIdMessage): AnnouncedPosition | null {
  const drone = message.drone;
  if (!drone || !isValidCoordinate(drone.lat, drone.lon)) return null;
  return {
    lat: drone.lat!,
    lon: drone.lon!,
    altM: drone.altGeoM ?? drone.altBaroM ?? null,
    heightM: drone.heightM ?? null,
    speedMs: drone.speedMs ?? null,
    trackDeg: drone.trackDeg ?? null,
  };
}

function pilotPosition(pilot: RemoteIdPilot | null | undefined): { lat: number; lon: number; source: string | null } | null {
  if (!pilot || !isValidCoordinate(pilot.lat, pilot.lon)) return null;
  return { lat: pilot.lat!, lon: pilot.lon!, source: pilot.source ?? null };
}

function extendTrail(trail: [number, number][], position: AnnouncedPosition): void {
  const last = trail.at(-1);
  if (last && distanceM(last[1], last[0], position.lat, position.lon) < TRAIL_STEP_M) return;
  trail.push([round6(position.lon), round6(position.lat)]);
  if (trail.length > TRAIL_LENGTH) trail.shift();
}

function round6(value: number): number {
  return Math.round(value * 1e6) / 1e6;
}
