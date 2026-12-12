import { OMNI_ANTENNA, YAGI_ANTENNA } from "../../shared/antenna.ts";
import { bandOfFrequency, scanPlanFor } from "../../shared/bands.ts";
import { bearingDeg, destination, distanceM, normalizeDeg, toLocal, type LocalFrame } from "../../shared/geo.ts";
import type {
  Antenna,
  AntennaKind,
  ClientMessage,
  HelloMessage,
  LatLon,
  PoseMessage,
  ServerMessage,
  SimParams,
  TaskMessage,
} from "../../shared/protocol.ts";
import { nextLinkId, type Link } from "../link.ts";
import type { Packet } from "./airwaves.ts";
import type { EmitterBeacon } from "./beacon.ts";
import { synthesizeCu8 } from "./iqSynth.ts";
import { SIM_ORDERS, SimOrderRunner } from "./orderRunner.ts";
import { pointAlongPingPong } from "./path.ts";
import {
  amplitudeSampleDb,
  canHear,
  interfererHits,
  meanReceivedDbfs,
  spectrumBins,
  type Interferer,
  type PacketHit,
  type RadioEmitter,
  type RadioReceiver,
  type Tuning,
} from "./radio.ts";
import { gaussian, hashSeed, seededRng, type Rng } from "./random.ts";
import { PassiveRangeEstimator } from "./rangeEstimate.ts";
import { senseAround } from "./sensing.ts";
import { SDR_SPECS, type SdrModel, type SdrSpec, type SimAgentClass } from "./sdrModels.ts";
import { makeShadowingField, type ShadowingField } from "./shadowing.ts";
import { WifiListener } from "./wifiListener.ts";

const AMPLITUDE_DT_MS = 20;
const AMPLITUDE_FLUSH_MS = 200;
const SCAN_DWELL_MS = 250;
const TRACK_DWELL_MS = 500;
const POSE_PERIOD_MS = 1_000;
const IQ_PERIOD_MS = 1_000;
const IQ_SAMPLES = 2_048;
const BEARING_PERIOD_MS = 8_000;
const DETECTION_SNR_DB = 10;
const BEARING_MIN_SNR_DB = 8;
const FADING_SIGMA_DB = 2.5;
const RECEIVER_ALT_M = 1.5;
const GROUND_ALT_M = 380;
const GPS_NOISE_M = 2;
const NOISE_SPREAD_DB = 1.5;
const LORAWAN_CHANNELS_HZ = [868_100_000, 868_300_000, 868_500_000];

export type AgentSetup = {
  nodeId: string;
  name: string;
  agentClass: SimAgentClass;
  sdr: SdrModel;
  antennaKind: AntennaKind;
  lat: number;
  lon: number;
  headingDeg: number;
  path: LatLon[];
  speedMs: number;
  phoneNodeId: string | null;
};

export type AgentStep = {
  startMs: number;
  endMs: number;
  packets: Packet[];
  emitters: RadioEmitterWithPosition[];
  params: SimParams;
  frame: LocalFrame;
};

export type RadioEmitterWithPosition = RadioEmitter & { lat: number; lon: number; beacon: EmitterBeacon | null };

export type AgentOutput = {
  transmit(agent: SimAgent, message: ClientMessage): void;
  hostPose(phoneNodeId: string): PoseMessage | null;
};

export function antennaFor(kind: AntennaKind): Antenna {
  return kind === "directive" ? YAGI_ANTENNA : OMNI_ANTENNA;
}

export class SimAgent {
  readonly nodeId: string;
  readonly name: string;
  readonly agentClass: SimAgentClass;
  readonly sdr: SdrModel;
  readonly spec: SdrSpec;
  readonly antenna: Antenna;
  readonly phoneNodeId: string | null;
  readonly link: Link;
  lat: number;
  lon: number;
  headingDeg: number;
  path: LatLon[];
  speedMs: number;
  isFailed = false;
  isGreeted = false;
  task: TaskMessage | null = null;
  private travelledM = 0;
  private readonly rng: Rng;
  private readonly calibrationDb: number;
  private readonly compassBiasDeg: number;
  private readonly noiseOffsetDb: number;
  private readonly clockOffsetMs: number;
  private readonly interferers: Interferer[];
  private shadowing: ShadowingField;
  private shadowingCorrM = 0;
  private scanWindowIndex = 0;
  private dwellStartMs = 0;
  private dwellHits: PacketHit[] = [];
  private amplitudeT0 = 0;
  private amplitudeSamples: number[] = [];
  private lastBinHits: PacketHit[] = [];
  private nextPoseAt = 0;
  private nextIqAt = 0;
  private nextBearingAt = 0;
  private trackedHeadingDeg: number | null = null;
  private readonly wifiListener: WifiListener | null;
  private readonly orderRunner: SimOrderRunner;
  private readonly rangeEstimator: PassiveRangeEstimator;

  constructor(setup: AgentSetup, params: SimParams) {
    this.nodeId = setup.nodeId;
    this.name = setup.name;
    this.agentClass = setup.agentClass;
    this.sdr = setup.sdr;
    this.spec = SDR_SPECS[setup.sdr];
    this.antenna = antennaFor(setup.antennaKind);
    this.phoneNodeId = setup.phoneNodeId;
    this.lat = setup.lat;
    this.lon = setup.lon;
    this.headingDeg = setup.headingDeg;
    this.path = setup.path;
    this.speedMs = setup.speedMs;
    this.rng = seededRng(hashSeed(setup.nodeId));
    this.calibrationDb = gaussian(this.rng) * params.calibrationSigmaDb;
    this.compassBiasDeg = setup.phoneNodeId ? 0 : gaussian(this.rng) * params.compassErrorDeg;
    this.noiseOffsetDb = (this.rng() * 2 - 1) * NOISE_SPREAD_DB;
    this.clockOffsetMs = Math.round(gaussian(this.rng) * 15);
    this.interferers = LORAWAN_CHANNELS_HZ.map((freqHz) => ({
      freqHz,
      bwHz: 125_000,
      powerDbfs: params.noiseFloorDb + 8 + this.rng() * 18,
      dutyCycle: 0.01 + this.rng() * 0.04,
    }));
    this.shadowing = makeShadowingField(hashSeed(`${setup.nodeId}:shadow`), params.shadowingCorrM);
    this.shadowingCorrM = params.shadowingCorrM;
    const isWifi = setup.agentClass === "phone-wifi" || setup.agentClass === "pc-wifi";
    this.orderRunner = new SimOrderRunner(setup.nodeId);
    this.rangeEstimator = new PassiveRangeEstimator(seededRng(hashSeed(`${setup.nodeId}:range`)));
    this.wifiListener = isWifi ? new WifiListener(setup.nodeId, setup.agentClass as "phone-wifi" | "pc-wifi", this.rng) : null;
    const agent = this;
    this.link = {
      linkId: nextLinkId("sim"),
      origin: "sim",
      send(message: ServerMessage) {
        agent.receive(message);
      },
    };
  }

  get isVirtual(): boolean {
    return this.phoneNodeId !== null;
  }

  hello(): HelloMessage {
    const base = {
      type: "hello" as const,
      nodeId: this.nodeId,
      name: this.name,
      kind: this.isVirtual ? ("sdr" as const) : ("sim" as const),
      agentClass: this.agentClass,
      ...(this.phoneNodeId ? { pairedWith: this.phoneNodeId } : {}),
    };
    if (this.wifiListener) {
      return {
        ...base,
        caps: {
          sdr: "none",
          radios: this.agentClass === "pc-wifi" ? ["wifi", "wifi-monitor", "ble"] : ["wifi", "ble"],
          fMinHz: this.spec.fMinHz,
          fMaxHz: this.spec.fMaxHz,
          maxRateHz: 0,
          iq: false,
          calDbm: 0,
          remoteId: true,
          antenna: this.antenna,
          orders: SIM_ORDERS[this.agentClass],
        },
      };
    }
    return {
      ...base,
      caps: {
        sdr: this.sdr,
        fMinHz: this.spec.fMinHz,
        fMaxHz: this.spec.fMaxHz,
        maxRateHz: this.spec.maxRateHz,
        iq: this.spec.iq,
        calDbm: null,
        antenna: this.antenna,
        orders: SIM_ORDERS[this.agentClass],
      },
    };
  }

  setPath(path: LatLon[]): void {
    this.path = path;
    this.travelledM = 0;
  }

  translate(dNorthM: number, dEastM: number): void {
    const moved = shift({ lat: this.lat, lon: this.lon }, dNorthM, dEastM);
    this.lat = moved.lat;
    this.lon = moved.lon;
    this.path = this.path.map((point) => shift(point, dNorthM, dEastM));
  }

  noiseFloorDb(params: SimParams): number {
    return params.noiseFloorDb + this.noiseOffsetDb;
  }

  step(context: AgentStep, output: AgentOutput): void {
    if (this.isFailed) return;
    if (!this.updatePosition(context, output)) return;
    if (!this.isGreeted) {
      output.transmit(this, this.hello());
      output.transmit(this, { type: "clock", nodeId: this.nodeId, offsetMs: this.clockOffsetMs, delayMs: 40 + Math.round(this.rng() * 30) });
      this.isGreeted = true;
      this.dwellStartMs = context.startMs;
      this.amplitudeT0 = context.startMs;
    }
    if (this.shadowingCorrM !== context.params.shadowingCorrM) {
      this.shadowing = makeShadowingField(hashSeed(`${this.nodeId}:shadow`), context.params.shadowingCorrM);
      this.shadowingCorrM = context.params.shadowingCorrM;
    }
    if (!this.isVirtual && context.endMs >= this.nextPoseAt) {
      output.transmit(this, this.pose(context.endMs, context.params));
      this.nextPoseAt = context.endMs + POSE_PERIOD_MS;
    }
    const receiver = this.receiver(context);
    this.runOrders(context, receiver, output);
    if (this.wifiListener) {
      this.wifiListener.step(context.endMs, this.task, receiver, context.emitters, context.params, (message) => output.transmit(this, message));
      return;
    }
    const meanPowers = new Map(
      context.emitters.filter((emitter) => canHear(receiver, emitter.profile)).map((emitter) => [emitter.emitterId, meanReceivedDbfs(receiver, emitter, context.params)]),
    );
    const tuning = this.tuning();
    const noise = this.noiseFloorDb(context.params);
    for (let binStart = context.startMs; binStart < context.endMs; binStart += AMPLITUDE_DT_MS) {
      const binEnd = Math.min(context.endMs, binStart + AMPLITUDE_DT_MS);
      const hits = [
        ...this.hitsDuring(context.packets, meanPowers, tuning, binStart, binEnd),
        ...interfererHits(tuning, this.interferers, binEnd - binStart, this.rng),
      ];
      this.dwellHits.push(...hits);
      this.lastBinHits = hits;
      if (this.task && this.task.mode !== "scan") this.amplitudeSamples.push(round1(amplitudeSampleDb(hits, noise, this.rng)));
    }
    this.flushDwell(context, tuning, noise, output);
    this.flushAmplitude(context.endMs, output);
    this.sendIq(context, tuning, noise, output);
    this.sendBearing(context, meanPowers, noise, output);
  }

  private runOrders(context: AgentStep, receiver: RadioReceiver, output: AgentOutput): void {
    if (!this.orderRunner.hasJobs) return;
    const sensing = senseAround({
      isWifi: this.wifiListener !== null,
      lat: this.lat,
      lon: this.lon,
      receiver,
      emitters: context.emitters,
      params: context.params,
      noiseDb: this.noiseFloorDb(context.params),
      rng: this.rng,
    });
    this.orderRunner.step(context.endMs, sensing, (message) => output.transmit(this, message));
  }

  private receive(message: ServerMessage): void {
    if (message.type === "order") this.orderRunner.receive(message);
    if (message.type === "orderCancel") this.orderRunner.cancel(message.orderId);
    if (message.type !== "task") return;
    this.task = message;
    this.dwellHits = [];
    this.amplitudeSamples = [];
    this.amplitudeT0 = 0;
    this.dwellStartMs = 0;
    if (message.mode === "scan") this.trackedHeadingDeg = null;
  }

  private updatePosition(context: AgentStep, output: AgentOutput): boolean {
    if (this.phoneNodeId) {
      const pose = output.hostPose(this.phoneNodeId);
      if (!pose) return false;
      this.lat = pose.lat;
      this.lon = pose.lon;
      this.headingDeg = pose.aimAzimuthDeg ?? pose.headingDeg ?? 0;
      return true;
    }
    const dtS = ((context.endMs - context.startMs) / 1000) * context.params.timeScale;
    if (this.path.length >= 2) {
      this.travelledM += this.speedMs * dtS;
      const point = pointAlongPingPong(this.path, this.travelledM);
      if (point) {
        this.lat = point.lat;
        this.lon = point.lon;
        this.headingDeg = point.headingDeg;
      }
    }
    if (this.trackedHeadingDeg !== null) this.headingDeg = this.trackedHeadingDeg;
    return true;
  }

  private receiver(context: AgentStep): RadioReceiver {
    const local = toLocal(context.frame, this.lat, this.lon);
    return {
      x: local.x,
      y: local.y,
      altM: RECEIVER_ALT_M,
      trueHeadingDeg: this.headingDeg,
      antenna: this.antenna,
      calibrationDb: this.calibrationDb,
      shadowing: this.shadowing,
      fMinHz: this.spec.fMinHz,
      fMaxHz: this.spec.fMaxHz,
    };
  }

  private tuning(): Tuning {
    if (this.task && this.task.mode !== "scan") {
      return { centerHz: this.task.centerHz, spanHz: Math.min(this.task.spanHz, this.spec.maxRateHz) };
    }
    const windows = this.scanWindows();
    return windows[this.scanWindowIndex % windows.length]!;
  }

  private scanWindows(): Tuning[] {
    const plan = this.task?.scanPlanHz ?? scanPlanFor(this.spec.fMinHz, this.spec.fMaxHz);
    const spanHz = this.spec.maxRateHz;
    const windows = plan.flatMap(([lowHz, highHz]) => {
      const count = Math.max(1, Math.ceil((highHz - lowHz) / spanHz));
      const step = (highHz - lowHz) / count;
      return Array.from({ length: count }, (_, index) => ({ centerHz: Math.round(lowHz + step * (index + 0.5)), spanHz }));
    });
    return windows.length > 0 ? windows : [{ centerHz: 868_000_000, spanHz }];
  }

  private hitsDuring(packets: Packet[], meanPowers: Map<string, number>, tuning: Tuning, startMs: number, endMs: number): PacketHit[] {
    const hits: PacketHit[] = [];
    for (const packet of packets) {
      if (packet.endMs <= startMs || packet.startMs >= endMs) continue;
      if (Math.abs(packet.channelHz - tuning.centerHz) > tuning.spanHz / 2 + packet.bwHz / 2) continue;
      const mean = meanPowers.get(packet.emitterId);
      if (mean === undefined) continue;
      hits.push({
        channelHz: packet.channelHz,
        bwHz: packet.bwHz,
        powerDbfs: mean + gaussian(this.rng) * FADING_SIGMA_DB,
        signature: packet.signature,
        emitterId: packet.emitterId,
      });
    }
    return hits;
  }

  private flushDwell(context: AgentStep, tuning: Tuning, noise: number, output: AgentOutput): void {
    if (this.dwellStartMs === 0) this.dwellStartMs = context.startMs;
    const isScanning = !this.task || this.task.mode === "scan";
    const dwellMs = isScanning ? SCAN_DWELL_MS : TRACK_DWELL_MS;
    if (context.endMs - this.dwellStartMs < dwellMs) return;
    const bins = spectrumBins(tuning, this.spec.binCount, this.dwellHits, noise, this.rng);
    output.transmit(this, {
      type: "spectrum",
      nodeId: this.nodeId,
      t: context.endMs,
      centerHz: tuning.centerHz,
      spanHz: tuning.spanHz,
      binsDb: bins,
      noiseFloorDb: round1(noise),
    });
    if (isScanning) {
      this.sendDetection(context, noise, output);
      this.scanWindowIndex = (this.scanWindowIndex + 1) % this.scanWindows().length;
    }
    this.dwellHits = [];
    this.dwellStartMs = context.endMs;
  }

  private sendDetection(context: AgentStep, noise: number, output: AgentOutput): void {
    const t = context.endMs;
    const strongest = (hits: PacketHit[]) => hits.reduce<PacketHit | null>((best, hit) => (!best || hit.powerDbfs > best.powerDbfs ? hit : best), null);
    const known = strongest(this.dwellHits.filter((hit) => hit.signature !== "unknown"));
    const candidate = known && known.powerDbfs - noise >= DETECTION_SNR_DB ? known : strongest(this.dwellHits);
    if (!candidate || candidate.powerDbfs - noise < DETECTION_SNR_DB) return;
    output.transmit(this, {
      type: "detection",
      nodeId: this.nodeId,
      t,
      freqHz: candidate.channelHz,
      bwHz: candidate.bwHz,
      rssiDb: round1(candidate.powerDbfs),
      snrDb: round1(candidate.powerDbfs - noise),
      signature: candidate.signature,
      confidence: candidate.signature === "unknown" ? 0.3 : 0.8,
      ...this.passiveRange(context, candidate),
    });
  }

  private passiveRange(context: AgentStep, hit: PacketHit): { rangeM?: number; rangeSigmaM?: number; rangeSource?: "passive" } {
    if (this.agentClass !== "sdr-wide" || this.isVirtual) return {};
    const emitter = context.emitters.find((candidate) => candidate.emitterId === hit.emitterId);
    if (!emitter) return {};
    const groundM = distanceM(this.lat, this.lon, emitter.lat, emitter.lon);
    const estimate = this.rangeEstimator.estimate(emitter.emitterId, Math.hypot(groundM, emitter.altM - RECEIVER_ALT_M));
    return { ...estimate, rangeSource: "passive" };
  }

  private flushAmplitude(now: number, output: AgentOutput): void {
    if (!this.task || this.task.mode === "scan") return;
    if (this.amplitudeT0 === 0) this.amplitudeT0 = now - this.amplitudeSamples.length * AMPLITUDE_DT_MS;
    if (this.amplitudeSamples.length * AMPLITUDE_DT_MS < AMPLITUDE_FLUSH_MS) return;
    output.transmit(this, {
      type: "amplitude",
      nodeId: this.nodeId,
      t0: Math.round(this.amplitudeT0),
      dtMs: AMPLITUDE_DT_MS,
      freqHz: this.task.centerHz,
      bwHz: this.task.spanHz,
      samplesDb: this.amplitudeSamples,
    });
    this.amplitudeT0 += this.amplitudeSamples.length * AMPLITUDE_DT_MS;
    this.amplitudeSamples = [];
  }

  private sendIq(context: AgentStep, tuning: Tuning, noise: number, output: AgentOutput): void {
    if (this.task?.mode !== "iq" || context.endMs < this.nextIqAt) return;
    this.nextIqAt = context.endMs + IQ_PERIOD_MS;
    const binWidthHz = tuning.spanHz / this.spec.binCount;
    const tones = this.lastBinHits
      .filter((hit) => hit.signature !== "unknown")
      .map((hit) => ({ offsetHz: hit.channelHz - tuning.centerHz, powerDbfs: hit.powerDbfs, bwHz: hit.bwHz, binWidthHz }));
    output.transmit(this, {
      type: "iq",
      nodeId: this.nodeId,
      t0: context.endMs,
      centerHz: tuning.centerHz,
      rateHz: tuning.spanHz,
      format: "cu8",
      dataB64: synthesizeCu8(IQ_SAMPLES, tuning.spanHz, noise, tones, this.rng),
    });
  }

  private sendBearing(context: AgentStep, meanPowers: Map<string, number>, noise: number, output: AgentOutput): void {
    if (this.antenna.kind !== "directive" || !this.task || this.task.mode === "scan") return;
    if (context.endMs < this.nextBearingAt) return;
    this.nextBearingAt = context.endMs + BEARING_PERIOD_MS;
    const band = bandOfFrequency(this.task.centerHz);
    const candidates = context.emitters
      .filter((emitter) => bandOfFrequency(emitter.profile.bandCenterHz)?.bandId === band?.bandId)
      .map((emitter) => ({ emitter, power: (meanPowers.get(emitter.emitterId) ?? -Infinity) - this.antenna.gainDbi }))
      .sort((a, b) => b.power - a.power);
    const best = candidates[0];
    if (!best || best.power - noise < BEARING_MIN_SNR_DB) return;
    const compassErrorDeg = context.params.compassErrorDeg;
    const trueAzimuth = bearingDeg(this.lat, this.lon, best.emitter.lat, best.emitter.lon);
    const measured = normalizeDeg(trueAzimuth + this.compassBiasDeg + gaussian(this.rng) * (compassErrorDeg + 6));
    if (!this.isVirtual) this.trackedHeadingDeg = measured;
    output.transmit(this, {
      type: "bearing",
      nodeId: this.nodeId,
      t: context.endMs,
      freqHz: this.task.centerHz,
      azimuthDeg: round1(measured),
      sigmaDeg: Math.round(compassErrorDeg + 10),
      method: "sweep",
    });
  }

  private pose(t: number, params: SimParams): PoseMessage {
    const jittered = destination(this.lat, this.lon, this.rng() * 360, Math.abs(gaussian(this.rng)) * GPS_NOISE_M);
    return {
      type: "pose",
      nodeId: this.nodeId,
      t,
      lat: round7(jittered.lat),
      lon: round7(jittered.lon),
      altM: GROUND_ALT_M,
      accM: 4,
      headingDeg: round1(normalizeDeg(this.headingDeg + this.compassBiasDeg)),
      pitchDeg: 0,
      rollDeg: 0,
      headingAccDeg: Math.round(params.compassErrorDeg),
    };
  }
}

export function shift(point: LatLon, dNorthM: number, dEastM: number): LatLon {
  const metersPerDegLat = 111_195;
  const metersPerDegLon = metersPerDegLat * Math.cos((point.lat * Math.PI) / 180);
  return { lat: point.lat + dNorthM / metersPerDegLat, lon: point.lon + dEastM / metersPerDegLon };
}

function round1(value: number): number {
  return Math.round(value * 10) / 10;
}

function round7(value: number): number {
  return Math.round(value * 1e7) / 1e7;
}
