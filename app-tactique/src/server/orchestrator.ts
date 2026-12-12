import { bandOfFrequency, bandSpanHz, canTune, scanPlanFor, formatMhz, type Band } from "../shared/bands.ts";
import type {
  AmplitudeMessage,
  Antenna,
  BearingMessage,
  BearingRay,
  DetectionMessage,
  FusionParams,
  Signature,
  SignalAnalysis,
  TaskMessage,
  TaskMode,
  TrackState,
  TrackStatus,
} from "../shared/protocol.ts";
import { isSdrClass } from "../shared/agentClass.ts";
import { canMeasureBand, comparableGroup, isCalibrated } from "./capability.ts";
import type { MacTarget } from "./identifiedTracks.ts";
import type { EventLog } from "./events.ts";
import { DEFAULT_FUSION_PARAMS, TrackFusion, type GeoBearingObservation, type GeoRangeObservation, type GeoRssObservation } from "./fusion/trackFusion.ts";
import { familyLabel, isSaferAnalysis, signatureOfFamily } from "../shared/signalAnalysis.ts";
import type { NodeRecord, NodeRegistry } from "./registry.ts";
import { REPORT_LIFETIME_MS, StationReportBook } from "./stationReports.ts";

export const DETECTION_SNR_DB = 10;
export const SEES_SIGNAL_MARGIN_DB = 8;
export const CONFIRMING_NODES = 2;
const UNKNOWN_MIN_CONFIDENCE = 0.4;
const AMPLITUDE_WINDOW_MS = 3_000;
const AMPLITUDE_RETENTION_MS = 6_000;
const BEARING_RETENTION_MS = 25_000;
const LOST_AFTER_MS = 12_000;
const FORGET_AFTER_MS = 40_000;
const TASK_DURATION_MS = 8_000;
const TASK_RENEW_MS = 5_000;
const SLOT_MS = 4_000;
const SCOUT_SLOT_MS = 4_000;
const SCOUT_MIN_SCANNERS = 2;
const SCOUT_MIN_SLOTS = 3;
const IQ_SWITCH_MARGIN_DB = 3;
const RSS_PERCENTILE = 0.9;
const MIN_WINDOW_SAMPLES = 5;
const MIN_BURSTS = 3;
const NOISE_PERCENTILE = 0.2;
const SCAN_CENTER_HZ = 868_000_000;
const SCAN_SPAN_HZ = 2_400_000;
const RTL_MAX_RATE_HZ = 2_400_000;
const WIFI_CHANNEL_SPAN_HZ = 20_000_000;
const MAC_SLOT_MS = 6_000;
const ANALYSIS_FRESHNESS_MS = 60_000;
const FAMILY_MIN_CONFIDENCE = 0.5;
const LOBE_SIGMA_SHARE = 0.25;

type TimedSample = { t: number; db: number };

type Track = {
  trackId: string;
  band: Band;
  centerHz: number;
  signature: Signature;
  status: TrackStatus;
  firstSeenT: number;
  lastDetectionAt: number;
  lastHeardAt: number;
  detectedBy: Set<string>;
  firstDetector: string;
  confirmedBy: string[];
  iqNodeId: string | null;
  samples: Map<string, TimedSample[]>;
  bearings: BearingMessage[];
  fusion: TrackFusion;
  reports: StationReportBook;
  analysis: SignalAnalysis | null;
};

export type NodeHearing = { nodeId: string; rssDb: number; noiseDb: number; isDetected: boolean };

export class Orchestrator {
  private readonly registry: NodeRegistry;
  private readonly events: EventLog;
  private readonly now: () => number;
  private tracks: Track[] = [];
  private trackCounter = 0;
  private taskCounter = 0;
  private slotStartedAt = 0;
  private slotIndex = 0;
  private scoutStartedAt = 0;
  private scoutIndex = 0;
  fusionParams: FusionParams = { ...DEFAULT_FUSION_PARAMS };
  macTargets: () => MacTarget[] = () => [];

  constructor(registry: NodeRegistry, events: EventLog, now: () => number) {
    this.registry = registry;
    this.events = events;
    this.now = now;
  }

  onDetection(message: DetectionMessage): void {
    const band = bandOfFrequency(message.freqHz);
    if (!band) return;
    if (message.snrDb < DETECTION_SNR_DB) return;
    if (message.signature === "unknown" && message.confidence < UNKNOWN_MIN_CONFIDENCE) return;
    const now = this.now();
    const existing = this.findTrack(band, message.signature);
    if (existing) {
      existing.lastDetectionAt = now;
      existing.detectedBy.add(message.nodeId);
      this.noteReport(existing, message, now);
      this.refineSignature(existing, message);
      this.noteAnalysis(existing, message.analysis ?? null, message.nodeId);
      if (existing.status === "lost") {
        existing.centerHz = message.freqHz;
        this.reviveTrack(existing, now);
      }
      return;
    }
    this.openTrack(band, message, now);
  }

  onAmplitude(message: AmplitudeMessage): void {
    const band = bandOfFrequency(message.freqHz);
    if (!band) return;
    const now = this.now();
    const measuredTracks = this.tracks.filter(
      (candidate) => candidate.band.bandId === band.bandId && followsTrackSignature(message.followedSignature, candidate.signature),
    );
    for (const track of measuredTracks) {
      const samples = track.samples.get(message.nodeId) ?? [];
      message.samplesDb.forEach((db, index) => samples.push({ t: message.t0 + index * message.dtMs, db }));
      track.samples.set(
        message.nodeId,
        samples.filter((sample) => now - sample.t < AMPLITUDE_RETENTION_MS),
      );
    }
    const record = this.registry.get(message.nodeId);
    if (record && message.samplesDb.length > 0) {
      const floorDb = record.amplitudeFloorDb ?? record.noiseFloorDb ?? percentile(message.samplesDb, NOISE_PERCENTILE);
      this.registry.noteSignalLevel(record, percentile(message.samplesDb, RSS_PERCENTILE), floorDb);
    }
  }

  onBearing(message: BearingMessage): void {
    const band = bandOfFrequency(message.freqHz);
    if (!band) return;
    for (const track of this.tracks.filter((candidate) => candidate.band.bandId === band.bandId)) {
      track.bearings = [...track.bearings.filter((bearing) => bearing.nodeId !== message.nodeId), message];
    }
    const record = this.registry.get(message.nodeId);
    this.events.add("info", `Relèvement ${record?.name ?? message.nodeId} : ${Math.round(message.azimuthDeg)}° ± ${Math.round(message.sigmaDeg)}°`, {
      kind: "bearing",
      nodeId: message.nodeId,
    });
  }

  tick(): void {
    const now = this.now();
    for (const track of this.tracks) {
      this.updateLifecycle(track, now);
      track.reports.prune(now);
    }
    this.tracks = this.tracks.filter((track) => {
      const isForgotten = track.status === "lost" && now - track.lastHeardAt > FORGET_AFTER_MS;
      if (isForgotten) this.events.add("info", `Piste ${track.trackId} effacée`, { kind: "track-forgotten", trackId: track.trackId });
      return !isForgotten;
    });
    this.assignTasks(now);
  }

  stepFusion(): void {
    const now = this.now();
    for (const track of this.activeTracks()) {
      const rss = this.rssObservations(track, now);
      const bearings = this.bearingObservations(track, now);
      track.fusion.step(now, rss, bearings, this.fusionParams, null, this.rangeObservations(track, now));
    }
  }

  resetTracks(): void {
    this.tracks = [];
    for (const record of this.registry.onlineMeasuringNodes()) this.sendScan(record, this.now());
  }

  credibleLevelAt(trackId: string, lat: number, lon: number): number | null {
    return this.tracks.find((track) => track.trackId === trackId)?.fusion.credibleLevelAt(lat, lon) ?? null;
  }

  noteCaptureAnalysis(trackId: string, analysis: SignalAnalysis, nodeId: string): void {
    const track = this.tracks.find((candidate) => candidate.trackId === trackId);
    if (track) this.noteAnalysis(track, analysis, nodeId);
  }

  hearings(trackId: string): NodeHearing[] {
    const track = this.tracks.find((candidate) => candidate.trackId === trackId);
    return track ? this.computeHearings(track, this.now()) : [];
  }

  tracksState(): TrackState[] {
    const now = this.now();
    return this.tracks.map((track) => {
      const output = track.fusion.output();
      return {
        trackId: track.trackId,
        freqHz: track.centerHz,
        signature: track.signature,
        confirmedBy: track.confirmedBy,
        estimate: output.estimate,
        heatmap: track.status === "lost" ? null : output.heatmap,
        status: track.status,
        detectedBy: [...track.detectedBy],
        iqNodeId: track.iqNodeId,
        firstSeenT: track.firstSeenT,
        trail: output.trail,
        bearings: this.bearingRays(track, now),
        reports: track.reports.list(now),
        analysis: track.analysis,
        lastSeenT: Math.max(track.lastHeardAt, track.lastDetectionAt),
      };
    });
  }

  private openTrack(band: Band, message: DetectionMessage, now: number): void {
    this.trackCounter += 1;
    const track: Track = {
      trackId: `k-${this.trackCounter}`,
      band,
      centerHz: message.freqHz,
      signature: message.signature,
      status: "candidate",
      firstSeenT: now,
      lastDetectionAt: now,
      lastHeardAt: now,
      detectedBy: new Set([message.nodeId]),
      firstDetector: message.nodeId,
      confirmedBy: [],
      iqNodeId: null,
      samples: new Map(),
      bearings: [],
      fusion: new TrackFusion(),
      reports: new StationReportBook(),
      analysis: null,
    };
    this.noteReport(track, message, now);
    this.tracks.push(track);
    const detector = this.registry.get(message.nodeId);
    this.events.add(
      "detection",
      `Détection ${signatureLabel(message.signature)} ${formatMhz(message.freqHz)} par ${detector?.name ?? message.nodeId} (SNR ${Math.round(message.snrDb)} dB). Vérification demandée à tous.`,
      { kind: "track-opened", trackId: track.trackId, nodeId: message.nodeId },
    );
    this.noteAnalysis(track, message.analysis ?? null, message.nodeId);
    this.assignTasks(now);
  }

  private noteReport(track: Track, message: DetectionMessage, now: number): void {
    const isExternalStation = this.registry.get(message.nodeId)?.caps.external === true;
    track.reports.note(message, isExternalStation, now);
  }

  private refineSignature(track: Track, message: DetectionMessage): void {
    if (track.signature !== "unknown" || message.signature === "unknown") return;
    track.signature = message.signature;
    const detector = this.registry.get(message.nodeId);
    this.events.add(
      "detection",
      `Piste ${track.trackId} identifiée : ${signatureLabel(message.signature)} ${formatMhz(message.freqHz)} selon ${detector?.name ?? message.nodeId}`,
      { kind: "signature-identified", trackId: track.trackId, nodeId: message.nodeId },
    );
  }

  private noteAnalysis(track: Track, analysis: SignalAnalysis | null, nodeId: string): void {
    if (!analysis || !isSaferAnalysis(analysis, track.analysis, ANALYSIS_FRESHNESS_MS)) return;
    const previousFamily = track.analysis?.family ?? null;
    track.analysis = analysis;
    const signature = signatureOfFamily(analysis.family);
    const name = this.registry.get(nodeId)?.name ?? nodeId;
    if (track.signature === "unknown" && signature !== "unknown" && analysis.confidence >= FAMILY_MIN_CONFIDENCE) {
      track.signature = signature;
      this.events.add("detection", `Piste ${track.trackId} identifiée par l'analyse du signal : ${familyLabel(analysis.family)} (${analysis.label}) selon ${name}`, {
        kind: "family-identified",
        trackId: track.trackId,
        nodeId,
      });
      return;
    }
    if (analysis.family !== previousFamily && analysis.family !== "unknown") {
      this.events.add("info", `Piste ${track.trackId} : forme de signal ${familyLabel(analysis.family)} (${analysis.label}) selon ${name}`, {
        kind: "family-identified",
        trackId: track.trackId,
        nodeId,
      });
    }
  }

  private reviveTrack(track: Track, now: number): void {
    track.status = "candidate";
    track.lastHeardAt = now;
    track.confirmedBy = [];
    track.fusion.reset();
    this.events.add("detection", `Piste ${track.trackId} réapparue, nouvelle vérification`, { kind: "track-revived", trackId: track.trackId });
  }

  private findTrack(band: Band, signature: Signature): Track | undefined {
    return this.tracks.find(
      (track) => track.band.bandId === band.bandId && (track.signature === signature || signature === "unknown" || track.signature === "unknown"),
    );
  }

  private activeTracks(): Track[] {
    return this.tracks.filter((track) => track.status !== "lost");
  }

  private updateLifecycle(track: Track, now: number): void {
    const hearings = this.computeHearings(track, now);
    const hearingNodes = hearings.filter((hearing) => hearing.isDetected);
    if (hearingNodes.length > 0) track.lastHeardAt = now;
    if (track.status === "lost") return;
    if (now - Math.max(track.lastHeardAt, track.lastDetectionAt) > LOST_AFTER_MS) {
      track.status = "lost";
      track.iqNodeId = null;
      this.events.add("warning", `Piste ${track.trackId} perdue : plus aucun nœud ne l'entend`, { kind: "track-lost", trackId: track.trackId });
      return;
    }
    const confirmers = hearingNodes.filter((hearing) => hearing.nodeId !== track.firstDetector).map((hearing) => hearing.nodeId);
    for (const hearing of hearingNodes) track.detectedBy.add(hearing.nodeId);
    track.confirmedBy = hearingNodes.map((hearing) => hearing.nodeId);
    if (track.status === "candidate" && confirmers.length >= this.confirmersNeeded(track)) {
      track.status = "confirmed";
      this.events.add(
        "alert",
        `Piste ${track.trackId} CONFIRMÉE : ${signatureLabel(track.signature)} ${track.band.label}, vue par ${hearingNodes.length} nœuds`,
        { kind: "track-confirmed", trackId: track.trackId },
      );
    }
    const margin = (hearing: NodeHearing) => hearing.rssDb - hearing.noiseDb;
    const eligible = hearingNodes.filter((hearing) => this.registry.get(hearing.nodeId)?.caps.iq !== false).sort((a, b) => margin(b) - margin(a));
    const strongest = eligible[0];
    const incumbent = eligible.find((hearing) => hearing.nodeId === track.iqNodeId);
    const keepsIncumbent = incumbent && strongest && margin(strongest) - margin(incumbent) < IQ_SWITCH_MARGIN_DB;
    const chosen = keepsIncumbent ? incumbent : strongest;
    const iqNodeId = track.status !== "confirmed" ? null : this.isBusyElsewhere(track) ? track.iqNodeId : (chosen?.nodeId ?? null);
    if (iqNodeId !== track.iqNodeId && iqNodeId) {
      const record = this.registry.get(iqNodeId);
      this.events.add("info", `Flux I/Q demandé à ${record?.name ?? iqNodeId} (signal le plus fort)`, { kind: "iq-request", trackId: track.trackId, nodeId: iqNodeId });
    }
    track.iqNodeId = iqNodeId;
  }

  private computeHearings(track: Track, now: number): NodeHearing[] {
    const result: NodeHearing[] = [];
    for (const [nodeId, samples] of track.samples) {
      const recent = samples.filter((sample) => now - sample.t < AMPLITUDE_WINDOW_MS).map((sample) => sample.db);
      if (recent.length < MIN_WINDOW_SAMPLES) continue;
      const record = this.registry.get(nodeId);
      if (!record?.isOnline) continue;
      const noiseDb = record.amplitudeFloorDb ?? record.noiseFloorDb ?? percentile(recent, NOISE_PERCENTILE);
      const bursts = recent.filter((db) => db - noiseDb >= SEES_SIGNAL_MARGIN_DB);
      const isDetected = bursts.length >= MIN_BURSTS;
      const rssDb = isDetected ? percentile(bursts, 0.5) : percentile(recent, RSS_PERCENTILE);
      result.push({ nodeId, rssDb, noiseDb, isDetected });
    }
    return result;
  }

  private rssObservations(track: Track, now: number): GeoRssObservation[] {
    const observations: GeoRssObservation[] = [];
    const isCalibratedNode = (nodeId: string) => {
      const record = this.registry.get(nodeId);
      return record ? isCalibrated(record) : false;
    };
    for (const hearing of comparableGroup(this.computeHearings(track, now), isCalibratedNode)) {
      const record = this.registry.get(hearing.nodeId);
      if (!record) continue;
      const pose = this.registry.effectivePose(record);
      if (!pose) continue;
      observations.push({
        nodeId: hearing.nodeId,
        lat: pose.lat,
        lon: pose.lon,
        altM: 1.5,
        rssDb: hearing.isDetected ? hearing.rssDb : hearing.noiseDb + SEES_SIGNAL_MARGIN_DB,
        isDetected: hearing.isDetected,
        headingDeg: pose.aimAzimuthDeg ?? pose.headingDeg ?? null,
        antenna: this.registry.effectiveAntenna(record),
      });
    }
    return observations;
  }

  private bearingObservations(track: Track, now: number): GeoBearingObservation[] {
    return track.bearings
      .filter((bearing) => now - bearing.t < BEARING_RETENTION_MS)
      .flatMap((bearing) => {
        const record = this.registry.get(bearing.nodeId);
        const pose = record ? this.registry.effectivePose(record) : null;
        if (!pose) return [];
        const lobeSigmaDeg = record ? lobeSigmaOf(this.registry.effectiveAntenna(record)) : 0;
        return [
          {
            lat: pose.lat,
            lon: pose.lon,
            azimuthDeg: bearing.azimuthDeg,
            sigmaDeg: Math.max(bearing.sigmaDeg, lobeSigmaDeg),
            ageS: Math.max(0, now - bearing.t) / 1000,
          },
        ];
      });
  }

  private rangeObservations(track: Track, now: number): GeoRangeObservation[] {
    return track.reports.latest().flatMap(({ report, receivedAt }) => {
      if (report.rangeM === null || now - receivedAt > REPORT_LIFETIME_MS) return [];
      const record = this.registry.get(report.nodeId);
      const pose = record ? this.registry.effectivePose(record) : null;
      if (!pose) return [];
      return [{ lat: pose.lat, lon: pose.lon, rangeM: report.rangeM, sigmaM: report.rangeSigmaM, ageS: Math.max(0, now - receivedAt) / 1000 }];
    });
  }

  private bearingRays(track: Track, now: number): BearingRay[] {
    return track.bearings
      .filter((bearing) => now - bearing.t < BEARING_RETENTION_MS)
      .flatMap((bearing) => {
        const record = this.registry.get(bearing.nodeId);
        const pose = record ? this.registry.effectivePose(record) : null;
        if (!pose) return [];
        return [
          {
            nodeId: bearing.nodeId,
            lat: pose.lat,
            lon: pose.lon,
            azimuthDeg: bearing.azimuthDeg,
            sigmaDeg: bearing.sigmaDeg,
            ageMs: Math.max(0, now - bearing.t),
          },
        ];
      });
  }

  private assignTasks(now: number): void {
    const active = this.activeTracks();
    if (active.length > 1 && now - this.slotStartedAt > SLOT_MS) {
      this.slotIndex = (this.slotIndex + 1) % active.length;
      this.slotStartedAt = now;
    }
    const radios = this.registry.onlineMeasuringNodes();
    const scoutId = this.scoutFor(radios, active, now);
    const macTargets = this.macTargets();
    for (const record of radios) {
      const macTarget = record.agentClass === "pc-wifi" ? this.macTargetFor(record, macTargets, now) : undefined;
      if (macTarget) {
        this.sendMacTask(record, macTarget, now);
        continue;
      }
      const track = record.nodeId === scoutId ? undefined : this.trackForNode(record, active);
      if (!track) {
        this.sendScan(record, now);
        continue;
      }
      const mode: TaskMode = track.iqNodeId === record.nodeId ? "iq" : "amplitude";
      this.sendTrackTask(record, track, mode, now);
    }
  }

  private isBusyElsewhere(track: Track): boolean {
    const record = track.iqNodeId ? this.registry.get(track.iqNodeId) : undefined;
    return Boolean(record?.isOnline && record.task && record.task.trackId !== track.trackId);
  }

  private confirmersNeeded(track: Track): number {
    const capable = this.registry.onlineMeasuringNodes().filter((record) => canMeasureBand(record, track.band, track.signature));
    return Math.max(1, Math.min(CONFIRMING_NODES, capable.length - 1));
  }

  private scoutFor(radios: NodeRecord[], active: Track[], now: number): string | null {
    const scanners = radios.filter((record) => isSdrClass(record.agentClass));
    if (active.length === 0 || scanners.length < SCOUT_MIN_SCANNERS) return null;
    if (now - this.scoutStartedAt > SCOUT_SLOT_MS) {
      this.scoutIndex += 1;
      this.scoutStartedAt = now;
    }
    const iqNodes = new Set(active.map((track) => track.iqNodeId));
    const candidates = scanners.sort((a, b) => a.nodeId.localeCompare(b.nodeId)).filter((record) => !iqNodes.has(record.nodeId));
    const slot = this.scoutIndex % Math.max(candidates.length, SCOUT_MIN_SLOTS);
    return candidates[slot]?.nodeId ?? null;
  }

  private trackForNode(record: NodeRecord, active: Track[]): Track | undefined {
    if (active.length === 0) return undefined;
    const audible = active.filter((track) => canMeasureBand(record, track.band, track.signature));
    if (audible.length === 0) return undefined;
    const slotTrack = active[this.slotIndex % active.length];
    return audible.find((track) => track === slotTrack) ?? audible[0];
  }

  private macTargetFor(record: NodeRecord, targets: MacTarget[], now: number): MacTarget | undefined {
    const reachable = targets.filter((target) => canTune(record.caps.fMinHz, record.caps.fMaxHz, target.freqHz));
    if (reachable.length === 0) return undefined;
    return reachable[Math.floor(now / MAC_SLOT_MS) % reachable.length];
  }

  private sendMacTask(record: NodeRecord, target: MacTarget, now: number): void {
    const current = record.task;
    const isSame = current?.mode === "amplitude" && current.mac === target.mac && current.centerHz === target.freqHz;
    if (isSame && now - record.taskSentAt < TASK_RENEW_MS) return;
    this.taskCounter += 1;
    this.registry.assignTask(
      record,
      {
        type: "task",
        taskId: `t-${this.taskCounter}`,
        mode: "amplitude",
        centerHz: target.freqHz,
        spanHz: WIFI_CHANNEL_SPAN_HZ,
        durationMs: TASK_DURATION_MS,
        trackId: target.trackId,
        mac: target.mac,
      },
      now,
    );
  }

  private sendScan(record: NodeRecord, now: number): void {
    const current = record.task;
    if (current?.mode === "scan") return;
    this.taskCounter += 1;
    this.registry.assignTask(
      record,
      {
        type: "task",
        taskId: `t-${this.taskCounter}`,
        mode: "scan",
        centerHz: SCAN_CENTER_HZ,
        spanHz: SCAN_SPAN_HZ,
        durationMs: 0,
        scanPlanHz: scanPlanFor(record.caps.fMinHz, record.caps.fMaxHz),
      },
      now,
    );
  }

  private sendTrackTask(record: NodeRecord, track: Track, mode: TaskMode, now: number): void {
    const maxSpan = record.caps.maxRateHz ?? RTL_MAX_RATE_HZ;
    const spanHz = Math.min(maxSpan, bandSpanHz(track.band));
    const centerHz = Math.round(clamp(track.centerHz, track.band.lowHz + spanHz / 2, track.band.highHz - spanHz / 2));
    const current = record.task;
    const isSame = current?.mode === mode && current.centerHz === centerHz && current.trackId === track.trackId;
    if (isSame && now - record.taskSentAt < TASK_RENEW_MS) return;
    this.taskCounter += 1;
    const task: TaskMessage = {
      type: "task",
      taskId: `t-${this.taskCounter}`,
      mode,
      centerHz,
      spanHz,
      durationMs: mode === "iq" ? TASK_DURATION_MS / 2 : TASK_DURATION_MS,
      trackId: track.trackId,
    };
    this.registry.assignTask(record, task, now);
  }
}

function lobeSigmaOf(antenna: Antenna | null): number {
  return antenna?.kind === "directive" ? antenna.beamwidthDeg * LOBE_SIGMA_SHARE : 0;
}

function followsTrackSignature(followed: Signature | undefined, trackSignature: Signature): boolean {
  if (!followed || followed === "unknown" || trackSignature === "unknown") return true;
  return followed === trackSignature;
}

export function signatureLabel(signature: Signature): string {
  const labels: Record<Signature, string> = {
    elrs: "ELRS",
    crossfire: "Crossfire",
    dji: "DJI",
    wifi: "Wi-Fi",
    "analog-video": "vidéo analogique",
    unknown: "signal inconnu",
  };
  return labels[signature];
}

export function percentile(values: number[], share: number): number {
  if (values.length === 0) return NaN;
  const sorted = [...values].sort((a, b) => a - b);
  const index = Math.min(sorted.length - 1, Math.max(0, Math.round(share * (sorted.length - 1))));
  return sorted[index]!;
}

function clamp(value: number, low: number, high: number): number {
  return Math.min(Math.max(value, low), Math.max(low, high));
}
