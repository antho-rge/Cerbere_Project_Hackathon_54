import { bearingDeg, destination, distanceM, toLocal, makeLocalFrame } from "../../shared/geo.ts";
import type {
  AgentClass,
  AntennaKind,
  ClientMessage,
  ControlCommand,
  EmissionKind,
  EventLevel,
  LatLon,
  PoseMessage,
  SimEmitterKind,
  SimEmitterState,
  SimParams,
  SimRemoteId,
  SimState,
} from "../../shared/protocol.ts";
import type { Link } from "../link.ts";
import { SimAgent, shift, type RadioEmitterWithPosition } from "./agent.ts";
import { packetsDuring } from "./airwaves.ts";
import { SPOOF_BEARING_DEG, defaultRemoteId, identityFor, sanitizeRemoteId, type EmitterBeacon, type EmitterIdentity } from "./beacon.ts";
import { EMISSION_PROFILES } from "./emission.ts";
import { pointAlongPingPong, toLonLatPairs } from "./path.ts";
import { gaussian, seededRng, type Rng } from "./random.ts";
import { scenarioById, type Offset, type TimelineStep } from "./scenarios.ts";
import { resolveEquipment, type SdrModel } from "./sdrModels.ts";

export const DEFAULT_CENTER: LatLon = { lat: 48.7152, lon: 6.2046 };
const AUTO_RECENTER_M = 3_000;
const DEFAULT_SCENARIO_ID = "traversee";
const MAX_STEP_MS = 250;
const WALK_SPEED_MS = 1.4;
const AGENT_NAMES = ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel", "India", "Juliett", "Kilo", "Lima"];

export const DEFAULT_SIM_PARAMS: SimParams = {
  noiseFloorDb: -55,
  shadowingSigmaDb: 4,
  shadowingCorrM: 60,
  pathLossExponent: 2.3,
  calibrationSigmaDb: 2,
  compassErrorDeg: 8,
  packetLoss: 0.02,
  latencyMeanMs: 80,
  latencyJitterMs: 40,
  timeScale: 1,
};

export type WorldHost = {
  transmit(link: Link, message: ClientMessage): void;
  hostPose(phoneNodeId: string): PoseMessage | null;
  hostName(phoneNodeId: string): string | null;
  forget(nodeId: string): void;
  event(level: EventLevel, text: string): void;
};

type SimEmitter = SimEmitterState & {
  path: LatLon[];
  travelledM: number;
  home: LatLon;
  trackDeg: number;
  identity: EmitterIdentity;
};

type Pending = { at: number; link: Link; message: ClientMessage };

export class SimWorld {
  isEnabled = true;
  scenarioId: string | null = null;
  center: LatLon = { ...DEFAULT_CENTER };
  params: SimParams = { ...DEFAULT_SIM_PARAMS };
  readonly agents = new Map<string, SimAgent>();
  readonly emitters = new Map<string, SimEmitter>();
  private readonly host: WorldHost;
  private readonly rng: Rng;
  private queue: Pending[] = [];
  private lastDeliveryAt = new Map<string, number>();
  private lastStepAt: number | null = null;
  private scenarioStartedAt: number | null = null;
  private timeline: TimelineStep[] = [];
  private agentCounter = 0;
  private emitterCounter = 0;
  private now = 0;

  constructor(host: WorldHost, seed: number) {
    this.host = host;
    this.rng = seededRng(seed);
  }

  step(now: number): void {
    this.now = now;
    const startMs = this.lastStepAt ?? now - 40;
    const endMs = Math.min(now, startMs + MAX_STEP_MS);
    this.lastStepAt = now;
    if (this.isEnabled && endMs > startMs) {
      this.moveEmitters(endMs - startMs);
      this.runTimeline(now);
      const radioEmitters = this.radioEmitters();
      const transmitters = [...this.emitters.values()].filter((emitter) => emitter.isActive);
      const packets = packetsDuring(transmitters, startMs, endMs, this.rng);
      const frame = makeLocalFrame(this.center.lat, this.center.lon);
      const context = { startMs, endMs, packets, emitters: radioEmitters, params: this.params, frame };
      const output = {
        transmit: (agent: SimAgent, message: ClientMessage) => this.enqueue(agent, message),
        hostPose: (phoneNodeId: string) => this.host.hostPose(phoneNodeId),
      };
      for (const agent of this.agents.values()) agent.step(context, output);
    }
    this.flushQueue(now);
  }

  apply(command: ControlCommand): boolean {
    switch (command.action) {
      case "loadScenario":
        return this.loadScenario(command.scenarioId);
      case "recenter":
        this.recenter({ lat: command.lat, lon: command.lon });
        return true;
      case "addAgent":
        this.addAgent({ lat: command.lat, lon: command.lon }, command.sdr, command.antenna, command.agentClass);
        return true;
      case "moveAgent":
        return this.withAgent(command.nodeId, (agent) => {
          agent.lat = command.lat;
          agent.lon = command.lon;
          agent.setPath([]);
        });
      case "removeAgent":
        return this.removeAgent(command.nodeId);
      case "setAgentPath":
        return this.withAgent(command.nodeId, (agent) => {
          agent.setPath(command.path.length >= 2 ? [{ lat: agent.lat, lon: agent.lon }, ...command.path] : []);
          agent.speedMs = WALK_SPEED_MS;
        });
      case "setAgentHeading":
        return this.withAgent(command.nodeId, (agent) => {
          agent.headingDeg = command.headingDeg;
        });
      case "failAgent":
        return this.setFailed(command.nodeId, command.isFailed);
      case "addEmitter":
        this.addEmitter(command.kind, command.emission, { lat: command.lat, lon: command.lon }, command.altM, [], 0, null);
        return true;
      case "setEmitterRemoteId":
        return this.withEmitter(command.emitterId, (emitter) => {
          emitter.remoteId = sanitizeRemoteId(command.remoteId);
        });
      case "moveEmitter":
        return this.withEmitter(command.emitterId, (emitter) => {
          emitter.lat = command.lat;
          emitter.lon = command.lon;
          emitter.path = [];
          emitter.travelledM = 0;
        });
      case "removeEmitter":
        return this.emitters.delete(command.emitterId);
      case "setEmitterPath":
        return this.withEmitter(command.emitterId, (emitter) => {
          emitter.path = command.path.length >= 2 ? [{ lat: emitter.lat, lon: emitter.lon }, ...command.path] : [];
          emitter.travelledM = 0;
          emitter.speedMs = command.speedMs;
        });
      case "setEmitterAlt":
        return this.withEmitter(command.emitterId, (emitter) => {
          emitter.altM = command.altM;
        });
      case "setSimParams":
        this.params = { ...this.params, ...sanitizeParams(command.params) };
        return true;
      case "setSimEnabled":
        this.setEnabled(command.isEnabled);
        return true;
      case "attachVirtualSdr":
        return this.attachVirtualSdr(command.phoneNodeId, command.antenna);
      case "detachVirtualSdr":
        return this.removeAgent(virtualSdrId(command.phoneNodeId));
      default:
        return false;
    }
  }

  loadScenario(scenarioId: string): boolean {
    const plan = scenarioById(scenarioId);
    if (!plan) return false;
    for (const agent of [...this.agents.values()].filter((candidate) => !candidate.isVirtual)) this.removeAgent(agent.nodeId);
    this.emitters.clear();
    this.scenarioId = scenarioId;
    this.scenarioStartedAt = null;
    this.timeline = [...plan.timeline];
    this.isEnabled = true;
    const at = (offset: Offset) => shift(this.center, offset[1], offset[0]);
    const created = plan.emitters.map((emitter) =>
      this.addEmitter(
        emitter.kind,
        emitter.emission,
        at(emitter.at),
        emitter.altM,
        (emitter.path ?? []).map(at),
        emitter.speedMs,
        null,
        emitter.name,
        emitter.remoteId,
      ),
    );
    plan.emitters.forEach((emitter, index) => {
      if (emitter.linkedToIndex === undefined) return;
      const target = created[emitter.linkedToIndex];
      if (target) created[index]!.linkedTo = target.emitterId;
    });
    for (const agent of plan.agents) {
      const position = at(agent.at);
      this.createAgent({
        name: agent.name,
        ...resolveEquipment(agent.sdr, agent.agentClass),
        antennaKind: agent.antenna,
        lat: position.lat,
        lon: position.lon,
        headingDeg: agent.headingDeg,
        path: (agent.path ?? []).map(at),
        speedMs: WALK_SPEED_MS,
        phoneNodeId: null,
      });
    }
    this.host.event("info", `Scénario « ${plan.info.title} » chargé`);
    return true;
  }

  recenter(target: LatLon): void {
    const frame = makeLocalFrame(this.center.lat, this.center.lon);
    const delta = toLocal(frame, target.lat, target.lon);
    for (const agent of this.agents.values()) if (!agent.isVirtual) agent.translate(delta.y, delta.x);
    for (const emitter of this.emitters.values()) {
      const moved = shift(emitter, delta.y, delta.x);
      emitter.lat = moved.lat;
      emitter.lon = moved.lon;
      emitter.path = emitter.path.map((point) => shift(point, delta.y, delta.x));
      emitter.home = shift(emitter.home, delta.y, delta.x);
    }
    this.center = { lat: target.lat, lon: target.lon };
    this.host.event("info", `Simulation amenée en ${target.lat.toFixed(5)}, ${target.lon.toFixed(5)}`);
  }

  truth(): SimEmitterState[] {
    return [...this.emitters.values()].map(({ path: _path, travelledM: _travelled, home: _home, trackDeg: _track, identity: _identity, ...state }) => ({
      ...state,
    }));
  }

  onNodeForgotten(nodeId: string): void {
    const agent = this.agents.get(nodeId);
    if (agent) agent.isGreeted = false;
  }

  state(): SimState {
    const agentPaths: Record<string, [number, number][]> = {};
    for (const agent of this.agents.values()) if (agent.path.length >= 2) agentPaths[agent.nodeId] = toLonLatPairs(agent.path);
    const emitterPaths: Record<string, [number, number][]> = {};
    for (const emitter of this.emitters.values()) if (emitter.path.length >= 2) emitterPaths[emitter.emitterId] = toLonLatPairs(emitter.path);
    return {
      isEnabled: this.isEnabled,
      scenarioId: this.scenarioId,
      centerLat: this.center.lat,
      centerLon: this.center.lon,
      emitters: this.truth(),
      params: this.params,
      agentPaths,
      emitterPaths,
    };
  }

  private enqueue(agent: SimAgent, message: ClientMessage): void {
    const isEssential = message.type === "hello" || message.type === "clock" || message.type === "detection";
    if (!isEssential && this.rng() < this.params.packetLoss) return;
    const latency = Math.max(5, this.params.latencyMeanMs + gaussian(this.rng) * this.params.latencyJitterMs);
    const at = Math.max(this.now + latency, this.lastDeliveryAt.get(agent.nodeId) ?? 0);
    this.lastDeliveryAt.set(agent.nodeId, at);
    this.queue.push({ at, link: agent.link, message });
  }

  private flushQueue(now: number): void {
    if (this.queue.length === 0) return;
    const due = this.queue.filter((entry) => entry.at <= now).sort((a, b) => a.at - b.at);
    this.queue = this.queue.filter((entry) => entry.at > now);
    for (const entry of due) this.host.transmit(entry.link, entry.message);
  }

  private moveEmitters(dtMs: number): void {
    const dtS = (dtMs / 1000) * this.params.timeScale;
    for (const emitter of this.emitters.values()) {
      if (emitter.path.length < 2 || emitter.speedMs <= 0) continue;
      emitter.travelledM += emitter.speedMs * dtS;
      const point = pointAlongPingPong(emitter.path, emitter.travelledM);
      if (!point) continue;
      if (distanceM(emitter.lat, emitter.lon, point.lat, point.lon) > 0.01) emitter.trackDeg = bearingDeg(emitter.lat, emitter.lon, point.lat, point.lon);
      emitter.lat = point.lat;
      emitter.lon = point.lon;
    }
  }

  private runTimeline(now: number): void {
    if (this.timeline.length === 0) return;
    this.scenarioStartedAt ??= now;
    const elapsedS = ((now - this.scenarioStartedAt) / 1000) * this.params.timeScale;
    const due = this.timeline.filter((step) => step.atS <= elapsedS);
    this.timeline = this.timeline.filter((step) => step.atS > elapsedS);
    for (const step of due) {
      const agent = [...this.agents.values()].find((candidate) => candidate.name === step.agentName);
      if (agent) this.setFailed(agent.nodeId, step.isFailed);
    }
  }

  private radioEmitters(): RadioEmitterWithPosition[] {
    const frame = makeLocalFrame(this.center.lat, this.center.lon);
    return [...this.emitters.values()]
      .filter((emitter) => emitter.isActive)
      .map((emitter) => ({
        emitterId: emitter.emitterId,
        ...toLocal(frame, emitter.lat, emitter.lon),
        lat: emitter.lat,
        lon: emitter.lon,
        altM: emitter.altM,
        kind: emitter.kind,
        profile: EMISSION_PROFILES[emitter.emission],
        beacon: this.beaconOf(emitter),
      }));
  }

  private beaconOf(emitter: SimEmitter): EmitterBeacon | null {
    if (!emitter.identity.mac) return null;
    const pilot = this.pilotOf(emitter);
    const spoof = emitter.remoteId?.spoofOffsetM ?? 0;
    const shifted = (point: LatLon) => (spoof > 0 ? destination(point.lat, point.lon, SPOOF_BEARING_DEG, spoof) : point);
    return {
      ...emitter.identity,
      remoteId: emitter.remoteId ?? null,
      announcedDrone: shifted({ lat: emitter.lat, lon: emitter.lon }),
      announcedPilot: shifted(pilot),
      altM: emitter.altM,
      speedMs: emitter.path.length >= 2 ? emitter.speedMs * this.params.timeScale : 0,
      trackDeg: emitter.trackDeg,
    };
  }

  private pilotOf(emitter: SimEmitter): LatLon {
    const linkedPilot = [...this.emitters.values()].find((candidate) => candidate.kind === "pilot" && candidate.linkedTo === emitter.emitterId);
    return linkedPilot ? { lat: linkedPilot.lat, lon: linkedPilot.lon } : emitter.home;
  }

  private addAgent(position: LatLon, sdr: SdrModel, antennaKind: AntennaKind, agentClass?: AgentClass): SimAgent {
    const usedNames = new Set([...this.agents.values()].map((agent) => agent.name));
    const name = AGENT_NAMES.find((candidate) => !usedNames.has(candidate)) ?? `Agent ${this.agentCounter + 1}`;
    return this.createAgent({
      name,
      ...resolveEquipment(sdr, agentClass),
      antennaKind,
      lat: position.lat,
      lon: position.lon,
      headingDeg: 0,
      path: [],
      speedMs: WALK_SPEED_MS,
      phoneNodeId: null,
    });
  }

  private createAgent(setup: Omit<ConstructorParameters<typeof SimAgent>[0], "nodeId"> & { nodeId?: string }): SimAgent {
    this.agentCounter += 1;
    const agent = new SimAgent({ ...setup, nodeId: setup.nodeId ?? `sim-${this.agentCounter}` }, this.params);
    this.agents.set(agent.nodeId, agent);
    return agent;
  }

  private addEmitter(
    kind: SimEmitterKind,
    emission: EmissionKind,
    position: LatLon,
    altM: number,
    path: LatLon[],
    speedMs: number,
    linkedTo: string | null,
    name?: string,
    remoteId?: SimRemoteId | null,
  ): SimEmitter {
    this.emitterCounter += 1;
    const emitterId = `e-${this.emitterCounter}`;
    const identity = identityFor(emitterId, emission, kind);
    const emitter: SimEmitter = {
      emitterId,
      name: name ?? `${kind === "drone" ? "Drone" : "Pilote"} ${this.emitterCounter}`,
      kind,
      emission,
      lat: position.lat,
      lon: position.lon,
      altM,
      linkedTo,
      speedMs,
      isActive: true,
      remoteId: remoteId === undefined ? defaultRemoteId(emission, kind) : sanitizeRemoteId(remoteId),
      mac: identity.mac,
      uasId: identity.uasId,
      ssid: identity.ssid,
      path,
      travelledM: 0,
      home: { lat: position.lat, lon: position.lon },
      trackDeg: path.length >= 2 ? bearingDeg(path[0]!.lat, path[0]!.lon, path[1]!.lat, path[1]!.lon) : 0,
      identity,
    };
    this.emitters.set(emitter.emitterId, emitter);
    return emitter;
  }

  private removeAgent(nodeId: string): boolean {
    const agent = this.agents.get(nodeId);
    if (!agent) return false;
    this.agents.delete(nodeId);
    this.lastDeliveryAt.delete(nodeId);
    this.queue = this.queue.filter((entry) => entry.link !== agent.link);
    this.host.forget(nodeId);
    return true;
  }

  private setFailed(nodeId: string, isFailed: boolean): boolean {
    return this.withAgent(nodeId, (agent) => {
      if (agent.isFailed === isFailed) return;
      agent.isFailed = isFailed;
      if (!isFailed) agent.isGreeted = false;
      this.host.event(isFailed ? "warning" : "info", isFailed ? `${agent.name} ne répond plus (panne simulée)` : `${agent.name} revient en ligne`);
    });
  }

  private setEnabled(isEnabled: boolean): void {
    if (this.isEnabled === isEnabled) return;
    this.isEnabled = isEnabled;
    for (const agent of this.agents.values()) {
      agent.isGreeted = false;
      if (!isEnabled) this.host.forget(agent.nodeId);
    }
    if (!isEnabled) this.queue = [];
    this.host.event("info", isEnabled ? "Simulation activée" : "Simulation coupée");
  }

  private attachVirtualSdr(phoneNodeId: string, antennaKind: AntennaKind): boolean {
    const nodeId = virtualSdrId(phoneNodeId);
    this.removeAgent(nodeId);
    const pose = this.host.hostPose(phoneNodeId);
    if (pose && distanceM(pose.lat, pose.lon, this.center.lat, this.center.lon) > AUTO_RECENTER_M) this.recenter({ lat: pose.lat, lon: pose.lon });
    if (this.emitters.size === 0) {
      if (pose) this.center = { lat: pose.lat, lon: pose.lon };
      this.loadScenario(DEFAULT_SCENARIO_ID);
    }
    const hostName = this.host.hostName(phoneNodeId) ?? phoneNodeId;
    this.createAgent({
      nodeId,
      name: `${hostName} SDR virtuel`,
      sdr: "rtlsdr",
      agentClass: "sdr-narrow",
      antennaKind,
      lat: pose?.lat ?? this.center.lat,
      lon: pose?.lon ?? this.center.lon,
      headingDeg: pose?.headingDeg ?? 0,
      path: [],
      speedMs: 0,
      phoneNodeId,
    });
    this.host.event("info", `SDR virtuel ${antennaKind === "directive" ? "directif" : "omni"} branché sur ${hostName}`);
    return true;
  }

  private withAgent(nodeId: string, change: (agent: SimAgent) => void): boolean {
    const agent = this.agents.get(nodeId);
    if (!agent) return false;
    change(agent);
    return true;
  }

  private withEmitter(emitterId: string, change: (emitter: SimEmitter) => void): boolean {
    const emitter = this.emitters.get(emitterId);
    if (!emitter) return false;
    change(emitter);
    return true;
  }
}

export function virtualSdrId(phoneNodeId: string): string {
  return `v-${phoneNodeId}`;
}

function sanitizeParams(params: Partial<SimParams>): Partial<SimParams> {
  const clean: Partial<SimParams> = {};
  for (const [key, value] of Object.entries(params)) {
    if (typeof value === "number" && Number.isFinite(value)) (clean as Record<string, number>)[key] = value;
  }
  if (clean.timeScale !== undefined) clean.timeScale = Math.min(10, Math.max(0, clean.timeScale));
  if (clean.packetLoss !== undefined) clean.packetLoss = Math.min(0.9, Math.max(0, clean.packetLoss));
  if (clean.shadowingCorrM !== undefined) clean.shadowingCorrM = Math.max(5, clean.shadowingCorrM);
  return clean;
}
