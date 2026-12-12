import { isWifiFrequency } from "../../shared/bands.ts";
import { distanceM } from "../../shared/geo.ts";
import type { AnnouncedDrone, TrackState } from "../../shared/protocol.ts";
import type { EventLog } from "../events.ts";

export const LINK_FRESH_MS = 5_000;
export const LINK_CONFIRM_STEPS = 3;
export const LINK_RELEASE_STEPS = 3;
export const LINK_MIN_GATE_M = 200;
export const LINK_RANGE_SIGMAS = 3;
export const LINK_CREDIBLE_SHARE = 0.95;
const DEFAULT_RANGE_LOG_SHARE = 0.7;
const FIVE_GHZ_LOW_HZ = 5_150_000_000;
const FIVE_GHZ_HIGH_HZ = 5_895_000_000;
const STATION_ALT_M = 1.5;
export const ANNOUNCED_CEP50_M = 15;
export const ANNOUNCED_CEP90_M = 30;

export type StationPosition = (nodeId: string) => { lat: number; lon: number } | null;
export type CredibleLevel = (trackId: string, lat: number, lon: number) => number | null;

type Link = { uasId: string; agreeing: number; disagreeing: number; isActive: boolean };

export type LinkContext = { stationAt: StationPosition; credibleLevelAt: CredibleLevel };

export class AnnouncedLinks {
  private readonly links = new Map<string, Link>();
  private readonly events: EventLog;

  constructor(events: EventLog) {
    this.events = events;
  }

  step(tracks: TrackState[], announced: AnnouncedDrone[], context: LinkContext): void {
    const candidates = tracks.filter(isLinkableTrack);
    const alive = new Set(candidates.map((track) => track.trackId));
    for (const trackId of this.links.keys()) if (!alive.has(trackId)) this.links.delete(trackId);
    const matches = exclusiveMatches(candidates, announced, context);
    for (const track of candidates) this.stepTrack(track, matches.get(track.trackId) ?? null);
  }

  apply(track: TrackState, announced: AnnouncedDrone[]): TrackState {
    const link = this.links.get(track.trackId);
    const drone = link?.isActive ? announced.find((candidate) => candidate.uasId === link.uasId) : undefined;
    const position = drone?.drone;
    if (!drone || !position || drone.isSuspect || drone.verdict === "suspect") return { ...track, positionSource: "mesurée", announcedUasId: null };
    return {
      ...track,
      vendor: track.vendor ?? drone.vendor ?? null,
      model: track.model ?? drone.model ?? null,
      estimate: track.estimate
        ? { ...track.estimate, lat: position.lat, lon: position.lon }
        : { lat: position.lat, lon: position.lon, cep50M: ANNOUNCED_CEP50_M, cep90M: ANNOUNCED_CEP90_M },
      speedMs: position.speedMs ?? track.speedMs ?? null,
      courseDeg: position.trackDeg ?? track.courseDeg ?? null,
      positionSource: "annoncée",
      announcedUasId: drone.uasId,
    };
  }

  linkedUasId(trackId: string): string | null {
    const link = this.links.get(trackId);
    return link?.isActive ? link.uasId : null;
  }

  reset(): void {
    this.links.clear();
  }

  private stepTrack(track: TrackState, match: AnnouncedDrone | null): void {
    const link = this.links.get(track.trackId);
    if (!link) {
      if (match) this.links.set(track.trackId, { uasId: match.uasId, agreeing: 1, disagreeing: 0, isActive: false });
      return;
    }
    if (match && match.uasId === link.uasId) {
      link.agreeing += 1;
      link.disagreeing = 0;
      if (!link.isActive && link.agreeing >= LINK_CONFIRM_STEPS) this.activate(track, link, match);
      return;
    }
    link.disagreeing += 1;
    link.agreeing = 0;
    if (link.disagreeing < LINK_RELEASE_STEPS) return;
    if (link.isActive) this.events.add("info", `Piste ${track.trackId} détachée du drone annoncé ${link.uasId} : l'annonce ne concorde plus avec la mesure`, { kind: "remoteid-unlinked", trackId: track.trackId });
    this.links.delete(track.trackId);
    if (match) this.links.set(track.trackId, { uasId: match.uasId, agreeing: 1, disagreeing: 0, isActive: false });
  }

  private activate(track: TrackState, link: Link, drone: AnnouncedDrone): void {
    link.isActive = true;
    const identity = [drone.vendor, drone.model].filter(Boolean).join(" ");
    this.events.add(
      "detection",
      `Piste ${track.trackId} rapprochée du drone annoncé ${drone.uasId}${identity ? ` (${identity})` : ""} : même bande, même instant, position annoncée compatible avec la mesure`,
      { kind: "remoteid-linked", trackId: track.trackId },
    );
  }
}

export function isLinkableTrack(track: TrackState): boolean {
  if (track.status === "lost" || track.mac || track.uasId) return false;
  return isWifiFrequency(track.freqHz) || (track.freqHz >= FIVE_GHZ_LOW_HZ && track.freqHz <= FIVE_GHZ_HIGH_HZ);
}

export function exclusiveMatches(tracks: TrackState[], announced: AnnouncedDrone[], context: LinkContext): Map<string, AnnouncedDrone> {
  const pairs = tracks
    .flatMap((track) => announced.map((drone) => ({ track, drone, score: agreement(track, drone, context) })))
    .filter((pair): pair is { track: TrackState; drone: AnnouncedDrone; score: number } => pair.score !== null)
    .sort((a, b) => a.score - b.score);
  const matches = new Map<string, AnnouncedDrone>();
  const usedDrones = new Set<string>();
  for (const pair of pairs) {
    if (matches.has(pair.track.trackId) || usedDrones.has(pair.drone.uasId)) continue;
    matches.set(pair.track.trackId, pair.drone);
    usedDrones.add(pair.drone.uasId);
  }
  return matches;
}

function isSignatureCompatible(track: TrackState, drone: AnnouncedDrone): boolean {
  const isDjiVendor = drone.vendor?.trim().toUpperCase() === "DJI";
  if (track.signature === "dji") return drone.vendor === null || drone.vendor === undefined || isDjiVendor;
  if (track.signature === "unknown") return true;
  return !isDjiVendor;
}

export function agreement(track: TrackState, drone: AnnouncedDrone, context: LinkContext): number | null {
  const position = drone.drone;
  if (!position || drone.isSuspect || drone.verdict === "suspect" || drone.lastSeenMs > LINK_FRESH_MS) return null;
  if (!isSignatureCompatible(track, drone)) return null;
  const evidence: number[] = [];
  const estimate = track.estimate;
  if (estimate) {
    const gapM = distanceM(position.lat, position.lon, estimate.lat, estimate.lon);
    const level = context.credibleLevelAt(track.trackId, position.lat, position.lon);
    const isCredible = gapM <= LINK_MIN_GATE_M || (level === null ? gapM <= estimate.cep90M : level <= LINK_CREDIBLE_SHARE);
    if (!isCredible) return null;
    evidence.push(gapM / Math.max(LINK_MIN_GATE_M, estimate.cep90M));
  }
  for (const report of track.reports ?? []) {
    if (report.rangeM === null) continue;
    const station = context.stationAt(report.nodeId);
    if (!station) continue;
    const slantM = Math.hypot(distanceM(station.lat, station.lon, position.lat, position.lon), (position.heightM ?? 0) - STATION_ALT_M);
    const sigmaM = report.rangeSigmaM ?? report.rangeM * DEFAULT_RANGE_LOG_SHARE;
    const z = Math.abs(slantM - report.rangeM) / Math.max(1, sigmaM);
    if (z > LINK_RANGE_SIGMAS) return null;
    evidence.push(z / LINK_RANGE_SIGMAS);
  }
  if (evidence.length === 0) return null;
  return evidence.reduce((sum, value) => sum + value, 0) / evidence.length;
}
