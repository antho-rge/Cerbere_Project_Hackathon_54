import { bandOfFrequency } from "../shared/bands.ts";
import { distanceM } from "../shared/geo.ts";
import type {
  AmplitudeMessage,
  CaptureMessage,
  CapturePointMessage,
  ClientMessage,
  ControlCommand,
  DetectionMessage,
  FeedMessage,
  FusionParams,
  IqMessage,
  SimEmitterState,
  SpectrumMessage,
  SpectrumRelayMessage,
  StateMessage,
  StationInfo,
  TrackState,
} from "../shared/protocol.ts";
import { AnnouncementBoard, type MeasuredTrack } from "./announcements.ts";
import type { Catalogue } from "./catalogue/catalogue.ts";
import { fallbackCatalogue } from "./catalogue/fallbackCatalogue.ts";
import { DroneRegistry } from "./drones/droneRegistry.ts";
import { MemoryDroneStore, type DroneStore } from "./drones/droneStore.ts";
import { OrderBook, type IssueResult, type OrderRequest } from "./orders/orderBook.ts";
import { EventLog } from "./events.ts";
import { IdentifiedTracks } from "./identifiedTracks.ts";
import { amplitudeFromIq } from "./iqPower.ts";
import type { Link } from "./link.ts";
import { Orchestrator, percentile } from "./orchestrator.ts";
import { ObservationBook } from "./observations/observationBook.ts";
import { NodeRegistry, type NodeRecord } from "./registry.ts";
import { EMISSION_PROFILES } from "./sim/emission.ts";
import { SimWorld } from "./sim/world.ts";
import { CapturePointBook } from "./stations/capturePointBook.ts";
import { checkCapturePoint } from "./stations/capturePointInput.ts";
import type { CapturePointStore } from "./stations/capturePointStore.ts";
import { listStations } from "./stations/stations.ts";
import { CameraDesk, type CameraResult } from "./cameras/cameraDesk.ts";
import type { CameraStore } from "./cameras/cameraStore.ts";
import { CameraWatch } from "./cameras/cameraWatch.ts";
import { CaptureBook } from "./iqCaptures/captureBook.ts";
import { CaptureFiles } from "./iqCaptures/captureFiles.ts";
import { JournalBook } from "./journal/journalBook.ts";
import type { LevelReading } from "./tracking/trackHistory.ts";
import { TrackPublisher } from "./tracking/trackPublisher.ts";
import type { StationLookup } from "./tracking/trackWatcher.ts";

const ORCHESTRATOR_PERIOD_MS = 250;
const FUSION_PERIOD_MS = 1_000;
const IQ_AMPLITUDE_GRACE_MS = 1_500;
const NOISE_PERCENTILE = 0.2;
const FOLLOWED_MAC_MARGIN_DB = 8;

export type EngineOptions = {
  droneStore?: DroneStore;
  catalogue?: Catalogue;
  capturePointStore?: CapturePointStore;
  cameraStore?: CameraStore;
  observationsDir?: string | null;
  journalDir?: string | null;
  capturesDir?: string | null;
};

export type CapturePointResult = { ok: true } | { ok: false; reason: string };

export type EngineListener = {
  received?(link: Link, message: ClientMessage, at: number): void;
  closed?(link: Link, at: number): void;
  spectrum?(message: SpectrumRelayMessage): void;
  feed?(message: FeedMessage, pairedWith: string | null): void;
};

export class Engine {
  readonly registry: NodeRegistry;
  readonly events: EventLog;
  readonly orchestrator: Orchestrator;
  readonly identified: IdentifiedTracks;
  readonly announcements: AnnouncementBoard;
  readonly world: SimWorld;
  readonly drones: DroneRegistry;
  readonly orders: OrderBook;
  readonly observations: ObservationBook;
  readonly publisher: TrackPublisher;
  readonly journal: JournalBook;
  readonly captures: CaptureBook;
  readonly cameraWatch: CameraWatch;
  private cameraDesk: CameraDesk;
  readonly now: () => number;
  catalogue: Catalogue;
  listener: EngineListener = {};
  truthOverride: SimEmitterState[] | null = null;
  private nextTickAt = 0;
  private nextFusionAt = 0;
  private readonly lastAmplitudeAt = new Map<string, number>();

  constructor(now: () => number, seed = 1, options: EngineOptions = {}) {
    this.now = now;
    this.registry = new NodeRegistry(new CapturePointBook(options.capturePointStore));
    this.events = new EventLog(now);
    this.journal = new JournalBook({ directory: options.journalDir ?? null });
    this.events.subscribe((entry) => this.journal.append(entry));
    this.captures = new CaptureBook(this.events, options.capturesDir ? new CaptureFiles(options.capturesDir) : null);
    this.catalogue = options.catalogue ?? fallbackCatalogue();
    this.orchestrator = new Orchestrator(this.registry, this.events, now);
    this.identified = new IdentifiedTracks(this.registry, this.events, now);
    this.orchestrator.macTargets = () => this.identified.followTargets();
    this.drones = new DroneRegistry(options.droneStore ?? new MemoryDroneStore(), this.catalogue, this.events, now);
    this.orders = new OrderBook(this.registry, this.events, now);
    this.announcements = new AnnouncementBoard(this.events, now);
    this.publisher = new TrackPublisher(this.events);
    this.cameraDesk = new CameraDesk(options.cameraStore, this.events, now);
    this.cameraWatch = new CameraWatch(this.events);
    this.observations = new ObservationBook(this.events, now, { directory: options.observationsDir ?? null });
    this.world = new SimWorld(
      {
        transmit: (link, message) => this.receive(link, message),
        hostPose: (phoneNodeId) => this.registry.get(phoneNodeId)?.pose ?? null,
        hostName: (phoneNodeId) => this.registry.get(phoneNodeId)?.name ?? null,
        forget: (nodeId) => this.registry.remove(nodeId),
        event: (level, text) => this.events.add(level, text),
      },
      seed,
    );
  }

  receive(link: Link, message: ClientMessage): boolean {
    const now = this.now();
    if (message.type === "ping") {
      link.send({ type: "pong", t0: message.t0, t1: now, t2: this.now() });
      return true;
    }
    if (message.type === "control") return this.control(message.command);
    if (message.type === "hello") {
      const previous = this.registry.get(message.nodeId);
      const record = this.registry.upsertFromHello(message, link, now);
      this.listener.received?.(link, message, now);
      this.greetCapturePoint(record);
      if (message.kind !== "ui" && (!previous || !previous.isOnline)) {
        this.events.add("info", `${message.name} connecté (${message.kind}${link.origin === "sim" ? ", simulé" : ""})`, { kind: "node-online", nodeId: message.nodeId });
      }
      return true;
    }
    const record = this.registry.get(message.nodeId);
    if (!record || record.link !== link) return false;
    this.registry.touch(message.nodeId, now);
    this.listener.received?.(link, message, now);
    switch (message.type) {
      case "pose":
        record.pose = message;
        record.poseReceivedAt = now;
        return true;
      case "spectrum":
        this.onSpectrum(record, message);
        return true;
      case "detection":
        this.onDetection(record, message, now);
        return true;
      case "remoteid":
        this.registry.noteSignalLevel(record, message.rssiDb, null);
        this.identified.onRemoteId(message, now);
        this.announcements.onRemoteId(message, record, now);
        return true;
      case "amplitude":
        this.onAmplitude(record, message, now);
        return true;
      case "iq":
        this.onIq(record, message, now);
        return true;
      case "bearing":
        this.orchestrator.onBearing(message);
        return true;
      case "clock":
        record.clockOffsetMs = Math.round(message.offsetMs);
        return true;
      case "orderStatus":
        this.orders.onStatus(message);
        return true;
      case "capture":
        this.onCapture(record, message, now);
        return true;
      case "sightings":
        this.observations.record(message, { nodeId: record.nodeId, name: record.name, pose: this.registry.effectivePose(record) });
        return true;
    }
    return false;
  }

  disconnect(link: Link): void {
    const now = this.now();
    for (const record of this.registry.detachLink(link)) {
      if (record.kind !== "ui") this.events.add("warning", `${record.name} déconnecté`, { kind: "node-offline", nodeId: record.nodeId });
    }
    this.listener.closed?.(link, now);
  }

  control(command: ControlCommand): boolean {
    switch (command.action) {
      case "resetTracks":
        this.resetTracks();
        this.events.add("info", "Pistes remises à zéro", { kind: "purge" });
        return true;
      case "setFusionParams":
        this.orchestrator.fusionParams = mergeFusionParams(this.orchestrator.fusionParams, command.params);
        return true;
      case "issueOrder":
        return this.issueOrder(command, null).ok;
      case "setCapturePoint":
        return this.setCapturePoint(command.point, null).ok;
      case "clearCapturePoint":
        return this.clearCapturePoint(command.targetNodeId, null).ok;
      case "setCamera":
        return this.setCamera(command.camera, null).ok;
      case "removeCamera":
        return this.removeCamera(command.cameraId, null).ok;
      case "cancelOrder":
        return this.orders.cancel(command.orderId);
      case "renameDrone":
        return this.drones.rename(command.droneId, command.name);
      case "clearDrones":
        this.drones.clear();
        return true;
      case "loadScenario": {
        const isLoaded = this.world.loadScenario(command.scenarioId);
        if (isLoaded) this.resetTracks();
        return isLoaded;
      }
      default:
        return this.world.apply(command);
    }
  }

  issueOrder(request: OrderRequest, issuedBy: string | null): IssueResult {
    return this.orders.issue(request, issuedBy, (trackId) => this.allTracks().find((track) => track.trackId === trackId));
  }

  setCapturePoint(input: unknown, markedBy: string | null): CapturePointResult {
    const book = this.registry.capturePoints;
    const isTargetKnown = (nodeId: string) => this.registry.get(nodeId) !== undefined || book.has(nodeId);
    const checked = checkCapturePoint(input, isTargetKnown, { markedBy, markedT: this.now() });
    if (!checked.ok) return checked;
    const point = checked.point;
    const target = this.registry.get(point.targetNodeId);
    book.set(point, target ? this.registry.stationIdentity(target) : null);
    this.registry.sendTo(point.targetNodeId, { type: "capturePoint", point });
    this.events.add("info", `Point de capture « ${point.name} » marqué pour ${target?.name ?? point.targetNodeId}${markedBy ? ` par ${this.nameOf(markedBy)}` : ""}`);
    return { ok: true };
  }

  clearCapturePoint(targetNodeId: unknown, clearedBy: string | null): CapturePointResult {
    const nodeId = typeof targetNodeId === "string" ? targetNodeId : "";
    if (!this.registry.capturePoints.clear(nodeId)) return { ok: false, reason: `aucun point de capture pour ${nodeId || "ce poste"}` };
    this.registry.sendTo(nodeId, { type: "capturePoint", point: null });
    this.events.add("info", `Point de capture effacé pour ${this.nameOf(nodeId)}${clearedBy ? ` par ${this.nameOf(clearedBy)}` : ""}`);
    return { ok: true };
  }

  get cameras(): CameraDesk {
    return this.cameraDesk;
  }

  useCameras(desk: CameraDesk): void {
    this.cameraDesk = desk;
    this.cameraWatch.reset();
  }

  setCamera(input: unknown, by: string | null): CameraResult {
    return this.cameraDesk.set(input, by ? this.nameOf(by) : null);
  }

  removeCamera(cameraId: unknown, by: string | null): CameraResult {
    return this.cameraDesk.remove(cameraId, by ? this.nameOf(by) : null);
  }

  stations(): StationInfo[] {
    return listStations(this.registry);
  }

  private greetCapturePoint(record: NodeRecord): void {
    const point = this.registry.capturePoints.pointOf(record.nodeId);
    if (!point) return;
    this.registry.capturePoints.rememberStation(record.nodeId, this.registry.stationIdentity(record));
    const message: CapturePointMessage = { type: "capturePoint", point };
    record.link?.send(message);
  }

  private nameOf(nodeId: string): string {
    return this.registry.get(nodeId)?.name ?? nodeId;
  }

  useCatalogue(catalogue: Catalogue): void {
    this.catalogue = catalogue;
    this.drones.useCatalogue(catalogue);
  }

  step(): void {
    const now = this.now();
    this.world.step(now);
    if (now >= this.nextTickAt) {
      this.nextTickAt = now + ORCHESTRATOR_PERIOD_MS;
      for (const record of this.registry.refreshOnline(now)) {
        if (record.kind !== "ui") this.events.add("warning", `${record.name} perdu : aucun message depuis plusieurs secondes`, { kind: "node-offline", nodeId: record.nodeId });
      }
      for (const record of this.registry.forgetSilent(now)) {
        if (record.kind !== "ui") this.events.add("info", `${record.name} retiré : aucune nouvelle depuis 60 s`, { kind: "node-forgotten", nodeId: record.nodeId });
        this.world.onNodeForgotten(record.nodeId);
      }
      this.orchestrator.tick();
      this.identified.tick();
      this.orders.tick();
    }
    if (now >= this.nextFusionAt) {
      this.nextFusionAt = now + FUSION_PERIOD_MS;
      this.orchestrator.stepFusion();
      this.identified.stepFusion(this.orchestrator.fusionParams);
      this.announcements.step(this.measuredTracks());
      const published = this.publisher.step(now, this.measuredTrackStates(), this.announcements.state(), {
        stationAt: (nodeId) => this.stationPosition(nodeId),
        credibleLevelAt: (trackId, lat, lon) => this.orchestrator.credibleLevelAt(trackId, lat, lon),
        stations: this.stationLookup(),
        readings: (track) => this.readings(track, now),
        withTruth: (track) => this.withTruth(track),
        captureCount: (trackId) => this.captures.countFor(trackId),
      });
      this.cameraWatch.observe(now, published, this.cameraDesk.all());
      this.drones.step({
        tracks: this.allTracks(),
        announced: this.announcements.state(),
        isSimulatedNode: (nodeId) => {
          const record = this.registry.get(nodeId);
          return record ? record.link?.origin === "sim" : null;
        },
      });
    }
  }

  measuredTracks(): MeasuredTrack[] {
    const band = this.orchestrator.tracksState().map((state) => ({
      state,
      credibleLevelAt: (lat: number, lon: number) => this.orchestrator.credibleLevelAt(state.trackId, lat, lon),
    }));
    const identified = this.identified.tracksState().map((state) => ({
      state,
      credibleLevelAt: (lat: number, lon: number) => this.identified.credibleLevelAt(state.trackId, lat, lon),
    }));
    return [...identified, ...band];
  }

  allTracks(): TrackState[] {
    const tracks = this.publisher.publish(this.measuredTrackStates(), this.announcements.state(), {
      captureCount: (trackId) => this.captures.countFor(trackId),
    });
    return tracks.map((track) => this.cameraWatch.decorate(track));
  }

  private stationLookup(): StationLookup {
    return {
      name: (nodeId) => this.nameOf(nodeId),
      position: (nodeId) => this.stationPosition(nodeId),
      all: () => this.registry.all().filter((record) => record.kind !== "ui" && record.isOnline).map((record) => record.nodeId),
    };
  }

  private readings(track: TrackState, now: number): LevelReading[] {
    const fromReports = (track.reports ?? []).map((report) => ({
      nodeId: report.nodeId,
      at: now - report.ageMs,
      rssiDb: report.rssiDb,
      snrDb: report.snrDb,
      rangeM: report.rangeM,
    }));
    const fromHearings = this.orchestrator
      .hearings(track.trackId)
      .filter((hearing) => hearing.isDetected)
      .map((hearing) => ({ nodeId: hearing.nodeId, at: now, rssiDb: round1(hearing.rssDb), snrDb: round1(hearing.rssDb - hearing.noiseDb), rangeM: null }));
    const fromIdentified = this.identified
      .levels(track.trackId)
      .map((level) => ({ nodeId: level.nodeId, at: level.at, rssiDb: level.rssiDb, snrDb: null, rangeM: null }));
    return [...fromReports, ...fromHearings, ...fromIdentified];
  }

  private stationPosition(nodeId: string): { lat: number; lon: number } | null {
    const record = this.registry.get(nodeId);
    const pose = record ? this.registry.effectivePose(record) : null;
    return pose ? { lat: pose.lat, lon: pose.lon } : null;
  }

  private measuredTrackStates(): TrackState[] {
    return [...this.orchestrator.tracksState(), ...this.identified.tracksState()];
  }

  private resetTracks(): void {
    this.orchestrator.resetTracks();
    this.identified.reset();
    this.announcements.reset();
    this.drones.forgetLiveTracks();
    this.publisher.reset();
    this.cameraWatch.reset();
  }

  truth(): SimEmitterState[] {
    return this.truthOverride ?? (this.world.isEnabled ? this.world.truth() : []);
  }

  state(): StateMessage {
    const now = this.now();
    const sim = this.world.state();
    return {
      type: "state",
      t: now,
      nodes: this.registry.toState(now),
      tracks: this.allTracks().map((track) => this.withTruth(track)),
      announced: this.announcements.state(),
      drones: this.drones.stateRecords(),
      orders: this.orders.state(),
      sim: this.truthOverride ? { ...sim, isEnabled: false, emitters: this.truthOverride } : sim,
      fusion: this.orchestrator.fusionParams,
      events: this.events.recent(),
      heard: this.observations.counts(),
      cameras: this.cameraDesk.all(),
    };
  }

  private withTruth(track: TrackState): TrackState {
    const estimate = track.estimate;
    const band = bandOfFrequency(track.freqHz);
    if (!estimate || !band) return { ...track, errorM: null, truthEmitterId: null };
    const isIdentified = Boolean(track.mac || track.uasId);
    const candidates = this.truth().filter((emitter) => {
      if (!emitter.isActive) return false;
      if (isIdentified) return (track.mac && emitter.mac === track.mac) || (track.uasId && emitter.uasId === track.uasId);
      return bandOfFrequency(EMISSION_PROFILES[emitter.emission].bandCenterHz)?.bandId === band.bandId;
    });
    const nearest = candidates
      .map((emitter) => ({ emitter, distance: distanceM(estimate.lat, estimate.lon, emitter.lat, emitter.lon) }))
      .sort((a, b) => a.distance - b.distance)[0];
    return { ...track, errorM: nearest ? Math.round(nearest.distance) : null, truthEmitterId: nearest?.emitter.emitterId ?? null };
  }

  private onDetection(record: NodeRecord, message: DetectionMessage, now: number): void {
    this.registry.noteSignalLevel(record, message.rssiDb, message.rssiDb - message.snrDb);
    if (message.mac) {
      this.identified.onDetection(message, now);
      return;
    }
    this.orchestrator.onDetection(message);
  }

  private onCapture(record: NodeRecord, message: CaptureMessage, now: number): void {
    const ref = this.captures.add(message, { nodeId: record.nodeId, name: record.name }, this.measuredTrackStates(), now);
    if (ref.trackId && ref.analysis) this.orchestrator.noteCaptureAnalysis(ref.trackId, ref.analysis, record.nodeId);
  }

  private onSpectrum(record: NodeRecord, message: SpectrumMessage): void {
    const noise = message.noiseFloorDb ?? (message.binsDb.length > 0 ? percentile(message.binsDb, NOISE_PERCENTILE) : null);
    if (noise !== null && Number.isFinite(noise)) record.noiseFloorDb = Math.round(noise * 10) / 10;
    this.listener.spectrum?.({
      type: "spectrumRelay",
      nodeId: message.nodeId,
      t: message.t,
      centerHz: message.centerHz,
      spanHz: message.spanHz,
      binsDb: message.binsDb,
      noiseFloorDb: record.noiseFloorDb,
      ...(message.band ? { band: message.band } : {}),
      ...(message.marks ? { marks: message.marks } : {}),
    });
  }

  private onAmplitude(record: NodeRecord, message: AmplitudeMessage, now: number): void {
    this.lastAmplitudeAt.set(record.nodeId, now);
    const floorDb = message.noiseFloorDb;
    if (typeof floorDb === "number" && Number.isFinite(floorDb)) record.amplitudeFloorDb = floorDb;
    this.orchestrator.onAmplitude(message);
    this.followMac(record, message, now);
    this.emitFeed(record, message);
  }

  private followMac(record: NodeRecord, message: AmplitudeMessage, now: number): void {
    const mac = record.task?.mac;
    if (!mac || typeof record.caps.calDbm !== "number" || typeof message.noiseFloorDb !== "number") return;
    const floorDb = message.noiseFloorDb;
    const heard = message.samplesDb.filter((db) => db - floorDb >= FOLLOWED_MAC_MARGIN_DB);
    if (heard.length === 0) return;
    this.identified.report({
      nodeId: record.nodeId,
      at: now,
      rssiDb: percentile(heard, 0.5),
      freqHz: message.freqHz,
      mac,
      uasId: null,
      source: "wifi-frame",
      signature: "wifi",
      label: null,
      transport: null,
    });
  }

  private onIq(record: NodeRecord, message: IqMessage, now: number): void {
    this.registry.recordIq(record, Math.floor((message.dataB64.length * 3) / 4), now);
    const lastAmplitude = this.lastAmplitudeAt.get(record.nodeId) ?? -Infinity;
    if (now - lastAmplitude < IQ_AMPLITUDE_GRACE_MS) return;
    const derived = amplitudeFromIq(message);
    if (!derived) return;
    const amplitude: AmplitudeMessage = {
      type: "amplitude",
      nodeId: message.nodeId,
      t0: message.t0,
      dtMs: derived.dtMs,
      freqHz: record.task?.centerHz ?? message.centerHz,
      bwHz: message.rateHz,
      samplesDb: derived.samplesDb,
    };
    this.orchestrator.onAmplitude(amplitude);
    this.emitFeed(record, amplitude);
  }

  private emitFeed(record: NodeRecord, message: AmplitudeMessage): void {
    this.listener.feed?.(
      {
        type: "feed",
        nodeId: record.nodeId,
        t0: message.t0,
        dtMs: message.dtMs,
        freqHz: message.freqHz,
        samplesDb: message.samplesDb,
        noiseFloorDb: record.amplitudeFloorDb ?? record.noiseFloorDb,
      },
      record.pairedWith,
    );
  }
}

export function mergeFusionParams(current: FusionParams, changes: Partial<FusionParams>): FusionParams {
  const next = { ...current };
  for (const [key, value] of Object.entries(changes) as [keyof FusionParams, unknown][]) {
    if (typeof current[key] === "number" && typeof value === "number" && Number.isFinite(value)) (next as Record<string, unknown>)[key] = value;
    if (typeof current[key] === "boolean" && typeof value === "boolean") (next as Record<string, unknown>)[key] = value;
  }
  next.cellM = Math.min(50, Math.max(5, next.cellM));
  next.rssTemperature = Math.min(1, Math.max(0.05, next.rssTemperature));
  next.forgetting = Math.min(0.5, Math.max(0, next.forgetting));
  next.shadowingSigmaDb = Math.max(1, next.shadowingSigmaDb);
  return next;
}

function round1(value: number): number {
  return Math.round(value * 10) / 10;
}
