import { isWifiFrequency } from "../shared/bands.ts";
import { distanceM } from "../shared/geo.ts";
import type {
  DetectionMessage,
  DetectionSource,
  FusionParams,
  RemoteIdMessage,
  Signature,
  TrackState,
  TrackStatus,
} from "../shared/protocol.ts";
import { comparableGroup, isCalibrated } from "./capability.ts";
import { identityLabel, meaningful, mergeIdentity, type DroneIdentity } from "../shared/droneIdentity.ts";
import { droneBases, isLocallyAdministered } from "./drones/droneBases.ts";
import type { EventLog } from "./events.ts";
import type { TxPowerPrior } from "./fusion/likelihood.ts";
import { TrackFusion, type GeoRssObservation } from "./fusion/trackFusion.ts";
import type { NodeRegistry } from "./registry.ts";

const REPORT_RETENTION_MS = 60_000;
const RECENT_MS = 30_000;
const AVERAGING_WINDOW_MS = 8_000;
const AGE_SIGMA_DB_PER_S = 0.25;
const WIFI_SIGMA_FLOOR_DB = 8;
const IDENTIFIED_TEMPERATURE_SHARE = 0.5;
const LOST_AFTER_MS = 30_000;
const FORGET_AFTER_MS = 90_000;
const DUPLICATE_GAP_MS = 150;
const LISTENING_POINT_SPACING_M = 60;
const LISTENING_POINT_WINDOW_MS = 20_000;
const CONFIRMING_NODES = 2;
const BLE_CENTER_HZ = 2_440_000_000;
const WIFI_BEACON_HZ = 2_437_000_000;
const BLE_PRIOR: TxPowerPrior = { meanDb: -38, sigmaDb: 8 };
const WIFI_PRIOR: TxPowerPrior = { meanDb: -28, sigmaDb: 10 };

export type MacTarget = { trackId: string; mac: string; freqHz: number };

export type IdentifiedReport = {
  nodeId: string;
  at: number;
  rssiDb: number;
  freqHz: number;
  mac: string | null;
  uasId: string | null;
  source: DetectionSource;
  signature: Signature;
  label: string | null;
  transport: string | null;
  ssid?: string | null;
  isLevelKnown?: boolean;
  vendor?: string | null;
  model?: string | null;
};

type RssReport = { at: number; rssiDb: number; lat: number | null; lon: number | null };

type IdentifiedTrack = {
  trackId: string;
  macs: Set<string>;
  mac: string | null;
  uasId: string | null;
  ssid: string | null;
  label: string | null;
  agentIdentity: DroneIdentity;
  source: DetectionSource;
  signature: Signature;
  freqHz: number;
  transport: string | null;
  status: TrackStatus;
  firstSeenT: number;
  lastReportAt: number;
  reports: Map<string, RssReport[]>;
  detectedBy: Set<string>;
  fusion: TrackFusion;
};

export class IdentifiedTracks {
  private readonly registry: NodeRegistry;
  private readonly events: EventLog;
  private readonly now: () => number;
  private tracks: IdentifiedTrack[] = [];
  private counter = 0;

  constructor(registry: NodeRegistry, events: EventLog, now: () => number) {
    this.registry = registry;
    this.events = events;
    this.now = now;
  }

  onDetection(message: DetectionMessage, at: number): void {
    this.report({
      nodeId: message.nodeId,
      at,
      rssiDb: message.rssiDb,
      freqHz: message.freqHz,
      mac: normalizeMac(message.mac),
      uasId: message.uasId ?? null,
      source: message.source ?? "wifi-frame",
      signature: message.signature,
      label: meaningful(message.model) ?? message.ssid ?? message.uasId ?? meaningful(message.vendor) ?? null,
      transport: message.transport ?? null,
      ssid: message.ssid ?? null,
      vendor: message.vendor ?? null,
      model: message.model ?? null,
    });
  }

  onRemoteId(message: RemoteIdMessage, at: number): void {
    const isBle = message.transport.toLowerCase().startsWith("ble");
    this.report({
      nodeId: message.nodeId,
      at,
      rssiDb: message.rssiDb,
      freqHz: isBle ? BLE_CENTER_HZ : WIFI_BEACON_HZ,
      mac: normalizeMac(message.mac),
      uasId: message.uasId ?? null,
      source: "remoteid",
      signature: isBle ? "unknown" : "wifi",
      label: message.uasId ?? null,
      transport: message.transport,
      isLevelKnown: message.isRssiKnown !== false,
    });
  }

  report(report: IdentifiedReport): void {
    if (!report.mac && !report.uasId) return;
    if (!Number.isFinite(report.rssiDb)) return;
    const track = this.find(report.mac, report.uasId) ?? this.findRotatingAccessPoint(report.mac, report.ssid ?? null) ?? this.open(report);
    if (report.mac) track.macs.add(report.mac);
    track.mac = report.mac && isRotatingGroup(track) ? report.mac : (track.mac ?? report.mac);
    track.agentIdentity.vendor ??= meaningful(report.vendor);
    track.agentIdentity.model ??= meaningful(report.model);
    track.uasId ??= report.uasId;
    track.label ??= report.label;
    track.ssid ??= report.ssid ?? null;
    track.transport ??= report.transport;
    if (report.source === "remoteid") track.source = "remoteid";
    if (track.signature === "unknown") track.signature = report.signature;
    track.freqHz = report.freqHz;
    track.lastReportAt = Math.max(track.lastReportAt, report.at);
    track.detectedBy.add(report.nodeId);
    const history = track.reports.get(report.nodeId) ?? [];
    const previous = history.at(-1);
    const isDuplicate = previous && Math.abs(previous.at - report.at) < DUPLICATE_GAP_MS && previous.rssiDb === report.rssiDb;
    const isUsableLevel = report.isLevelKnown !== false;
    if (isUsableLevel && !isDuplicate) history.push({ at: report.at, rssiDb: report.rssiDb, ...this.positionOf(report.nodeId) });
    track.reports.set(
      report.nodeId,
      history.filter((entry) => report.at - entry.at < REPORT_RETENTION_MS),
    );
    if (track.status === "lost") this.revive(track);
  }

  tick(): void {
    const now = this.now();
    for (const track of this.tracks) this.updateLifecycle(track, now);
    this.tracks = this.tracks.filter((track) => {
      const isForgotten = track.status === "lost" && now - track.lastReportAt > FORGET_AFTER_MS;
      if (isForgotten) this.events.add("info", `Piste ${track.trackId} (${describe(track)}) effacée`, { kind: "track-forgotten", trackId: track.trackId });
      return !isForgotten;
    });
  }

  stepFusion(params: FusionParams): void {
    const now = this.now();
    for (const track of this.tracks.filter((candidate) => candidate.status !== "lost")) {
      const observations = this.observations(track, now, params);
      const isCalibratedNode = (nodeId: string) => {
        const record = this.registry.get(nodeId);
        return record ? isCalibrated(record) : false;
      };
      const group = comparableGroup(observations, isCalibratedNode);
      const hasPrior = group.length > 0 && group.every((observation) => isCalibratedNode(observation.nodeId));
      const tempered = { ...params, rssTemperature: params.rssTemperature * IDENTIFIED_TEMPERATURE_SHARE };
      track.fusion.step(now, group, [], tempered, hasPrior ? priorFor(track) : null);
    }
  }

  credibleLevelAt(trackId: string, lat: number, lon: number): number | null {
    return this.tracks.find((track) => track.trackId === trackId)?.fusion.credibleLevelAt(lat, lon) ?? null;
  }

  tracksState(): TrackState[] {
    const now = this.now();
    return this.tracks.map((track) => {
      const output = track.fusion.output();
      const identity = identityOf(track);
      return {
        trackId: track.trackId,
        freqHz: track.freqHz,
        signature: track.signature,
        confirmedBy: this.recentNodes(track, now),
        estimate: output.estimate,
        heatmap: track.status === "lost" ? null : output.heatmap,
        status: track.status,
        detectedBy: [...track.detectedBy],
        iqNodeId: null,
        firstSeenT: track.firstSeenT,
        trail: output.trail,
        bearings: [],
        source: track.source,
        mac: track.mac,
        label: labelOf(track, identity),
        uasId: track.uasId,
        ssid: track.ssid,
        vendor: identity?.vendor ?? null,
        model: identity?.model ?? null,
        analysis: null,
        lastSeenT: track.lastReportAt,
      };
    });
  }

  reset(): void {
    this.tracks = [];
  }

  levels(trackId: string): { nodeId: string; at: number; rssiDb: number }[] {
    const track = this.tracks.find((candidate) => candidate.trackId === trackId);
    if (!track) return [];
    return [...track.reports.entries()].flatMap(([nodeId, reports]) => {
      const latest = reports.at(-1);
      return latest ? [{ nodeId, at: latest.at, rssiDb: latest.rssiDb }] : [];
    });
  }

  followTargets(): MacTarget[] {
    return this.tracks
      .filter((track) => track.status !== "lost" && track.mac !== null && track.signature === "wifi" && isWifiFrequency(track.freqHz))
      .map((track) => ({ trackId: track.trackId, mac: track.mac!, freqHz: track.freqHz }));
  }

  private find(mac: string | null, uasId: string | null): IdentifiedTrack | undefined {
    return (
      (mac ? this.tracks.find((track) => track.macs.has(mac)) : undefined) ??
      (uasId ? this.tracks.find((track) => track.uasId === uasId) : undefined)
    );
  }

  private findRotatingAccessPoint(mac: string | null, ssid: string | null): IdentifiedTrack | undefined {
    if (!mac || !ssid?.trim() || !isLocallyAdministered(mac)) return undefined;
    return this.tracks.find((track) => track.ssid === ssid && isRotatingGroup(track));
  }

  private open(report: IdentifiedReport): IdentifiedTrack {
    this.counter += 1;
    const track: IdentifiedTrack = {
      trackId: `m-${this.counter}`,
      macs: new Set(),
      mac: report.mac,
      uasId: report.uasId,
      ssid: report.ssid ?? null,
      label: report.label,
      agentIdentity: { vendor: null, model: null },
      source: report.source,
      signature: report.signature,
      freqHz: report.freqHz,
      transport: report.transport,
      status: "candidate",
      firstSeenT: report.at,
      lastReportAt: report.at,
      reports: new Map(),
      detectedBy: new Set(),
      fusion: new TrackFusion(),
    };
    this.tracks.push(track);
    if (report.source !== "remoteid") {
      const name = this.registry.get(report.nodeId)?.name ?? report.nodeId;
      this.events.add("detection", `Wi-Fi : ${describe(track)} vu par ${name}, piste ${track.trackId}`, { kind: "track-opened", trackId: track.trackId, nodeId: report.nodeId });
    }
    return track;
  }

  private revive(track: IdentifiedTrack): void {
    track.status = "candidate";
    track.fusion.reset();
    this.events.add("detection", `Piste ${track.trackId} (${describe(track)}) réapparue`, { kind: "track-revived", trackId: track.trackId });
  }

  private updateLifecycle(track: IdentifiedTrack, now: number): void {
    if (track.status === "lost") return;
    if (now - track.lastReportAt > LOST_AFTER_MS) {
      track.status = "lost";
      this.events.add("warning", `Piste ${track.trackId} (${describe(track)}) perdue : plus aucune nouvelle depuis 30 s`, { kind: "track-lost", trackId: track.trackId });
      return;
    }
    const isIdentified = track.source === "remoteid" && track.uasId !== null;
    if (track.status === "candidate" && (isIdentified || this.recentNodes(track, now).length >= CONFIRMING_NODES)) {
      track.status = "confirmed";
      this.events.add("detection", `Piste ${track.trackId} (${describe(track)}) confirmée`, { kind: "track-confirmed", trackId: track.trackId });
    }
  }

  private recentNodes(track: IdentifiedTrack, now: number): string[] {
    return [...track.reports.entries()]
      .filter(([, reports]) => reports.length > 0 && now - reports.at(-1)!.at < RECENT_MS)
      .map(([nodeId]) => nodeId);
  }

  private positionOf(nodeId: string): { lat: number | null; lon: number | null } {
    const record = this.registry.get(nodeId);
    const pose = record ? this.registry.effectivePose(record) : null;
    return { lat: pose?.lat ?? null, lon: pose?.lon ?? null };
  }

  private observations(track: IdentifiedTrack, now: number, params: FusionParams): GeoRssObservation[] {
    const observations: GeoRssObservation[] = [];
    for (const [nodeId, reports] of track.reports) {
      const record = this.registry.get(nodeId);
      const pose = record ? this.registry.effectivePose(record) : null;
      if (!record || !pose) continue;
      const latestAt = reports.at(-1)?.at ?? -Infinity;
      if (now - latestAt > REPORT_RETENTION_MS) continue;
      const fresh = reports.filter((entry) => latestAt - entry.at <= LISTENING_POINT_WINDOW_MS);
      for (const point of listeningPoints(fresh, pose)) {
        const latest = point.reports.at(-1)!;
        const window = point.reports.filter((entry) => entry.at >= latest.at - AVERAGING_WINDOW_MS);
        const meanDb = window.reduce((sum, entry) => sum + entry.rssiDb, 0) / window.length;
        const ageS = Math.max(0, now - latest.at) / 1000;
        observations.push({
          nodeId,
          lat: point.lat,
          lon: point.lon,
          altM: 1.5,
          rssDb: meanDb + (record.caps.calDbm ?? 0),
          isDetected: true,
          headingDeg: pose.aimAzimuthDeg ?? pose.headingDeg ?? null,
          antenna: this.registry.effectiveAntenna(record),
          sigmaDb: Math.hypot(Math.max(params.shadowingSigmaDb, WIFI_SIGMA_FLOOR_DB), AGE_SIGMA_DB_PER_S * ageS),
        });
      }
    }
    return observations;
  }
}

type ListeningPoint = { lat: number; lon: number; reports: RssReport[] };

function listeningPoints(reports: RssReport[], current: { lat: number; lon: number }): ListeningPoint[] {
  const points: ListeningPoint[] = [];
  for (const report of reports) {
    const lat = report.lat ?? current.lat;
    const lon = report.lon ?? current.lon;
    const last = points.at(-1);
    if (last && distanceM(last.lat, last.lon, lat, lon) < LISTENING_POINT_SPACING_M) {
      last.reports.push(report);
      continue;
    }
    points.push({ lat, lon, reports: [report] });
  }
  return points;
}

function isRotatingGroup(track: IdentifiedTrack): boolean {
  return Boolean(track.ssid?.trim()) && track.macs.size > 0 && [...track.macs].every((mac) => isLocallyAdministered(mac));
}

function identityOf(track: IdentifiedTrack): DroneIdentity | null {
  return mergeIdentity(track.agentIdentity, droneBases.identify({ uasId: track.uasId, ssid: track.ssid, mac: track.mac }));
}

function labelOf(track: IdentifiedTrack, identity: DroneIdentity | null): string | null {
  if (track.agentIdentity.model || track.ssid) return track.label;
  return identityLabel(identity) ?? track.label;
}

function priorFor(track: IdentifiedTrack): TxPowerPrior {
  const transport = track.transport?.toLowerCase() ?? "";
  return transport.startsWith("ble") ? BLE_PRIOR : WIFI_PRIOR;
}

function describe(track: IdentifiedTrack): string {
  const name = track.label ?? track.uasId ?? "émetteur";
  return track.mac && track.mac !== name ? `${name} (${track.mac})` : name;
}

export function normalizeMac(mac: string | null | undefined): string | null {
  if (!mac) return null;
  return mac.trim().toLowerCase();
}
