import type { ClientMessage, EmissionKind, OrderKind, OrderMessage, OrderResult, OrderStatus } from "../../shared/protocol.ts";
import type { SimAgentClass } from "./sdrModels.ts";

export const ACCEPT_AFTER_MS = 300;
export const RUN_AFTER_MS = 800;
export const PROGRESS_EVERY_MS = 1_000;
const MIN_RUN_MS = 2_000;
const IQ_BYTES_PER_SAMPLE = 2;
const FRAMES_PER_SECOND_HEARD = 10;
const WIFI_CHANNEL_SPAN_HZ = 20_000_000;
const DRONE_ID_SPAN_HZ = 15_360_000;

export const SIM_ORDERS: Record<SimAgentClass, OrderKind[]> = {
  "sdr-wide": ["watchBand", "lockChannel", "captureIq", "bearingSweep", "identify", "decodeDroneId"],
  "sdr-narrow": ["watchBand", "lockChannel", "captureIq"],
  "pc-wifi": ["followMac", "watchBand", "identify"],
  "phone-wifi": ["followMac"],
};

export const CANDIDATE_PROTOCOL: Record<EmissionKind, string> = {
  dji24: "dji-ocusync2",
  dji58: "dji-ocusync3",
  "wifi-parrot": "parrot-anafi",
  elrs868: "elrs-868",
  elrs433: "elrs-868",
  crossfire: "crossfire",
};

export type SensedEmitter = { levelDb: number; azimuthDeg: number; emission: EmissionKind; freqHz: number; uasId: string | null };

export type SimSensing = {
  noiseDb: number;
  strongestBetween(lowHz: number, highHz: number): SensedEmitter | null;
  macLevelDbm(mac: string): number | null;
};

type Job = {
  message: OrderMessage;
  startedMs: number | null;
  status: OrderStatus;
  nextProgressMs: number;
  samples: SensedSample[];
};

type SensedSample = { levelDb: number | null; azimuthDeg: number | null; emitter: SensedEmitter | null };

type Send = (message: ClientMessage) => void;

export class SimOrderRunner {
  private readonly nodeId: string;
  private jobs: Job[] = [];

  constructor(nodeId: string) {
    this.nodeId = nodeId;
  }

  get hasJobs(): boolean {
    return this.jobs.length > 0;
  }

  receive(message: OrderMessage): void {
    this.jobs.push({ message, startedMs: null, status: "sent", nextProgressMs: 0, samples: [] });
  }

  cancel(orderId: string): void {
    this.jobs = this.jobs.filter((job) => job.message.orderId !== orderId);
  }

  step(nowMs: number, sensing: SimSensing, send: Send): void {
    for (const job of this.jobs) this.advance(job, nowMs, sensing, send);
    this.jobs = this.jobs.filter((job) => job.status !== "done");
  }

  private advance(job: Job, nowMs: number, sensing: SimSensing, send: Send): void {
    job.startedMs ??= nowMs;
    const elapsed = nowMs - job.startedMs;
    const runMs = Math.max(MIN_RUN_MS, job.message.params.durationMs ?? MIN_RUN_MS);
    if (job.status === "sent" && elapsed >= ACCEPT_AFTER_MS) {
      job.status = "accepted";
      send(this.status(job, "accepted", 0, null));
    }
    if (job.status === "accepted" && elapsed >= RUN_AFTER_MS) {
      job.status = "running";
      job.nextProgressMs = nowMs;
    }
    if (job.status !== "running") return;
    if (nowMs >= job.nextProgressMs) {
      job.samples.push(sample(job.message, sensing));
      job.nextProgressMs = nowMs + PROGRESS_EVERY_MS;
      send(this.status(job, "running", Math.min(0.99, (elapsed - RUN_AFTER_MS) / runMs), null));
    }
    if (elapsed - RUN_AFTER_MS < runMs) return;
    job.status = "done";
    send(this.status(job, "done", 1, resultOf(job.message, job.samples, sensing, runMs)));
  }

  private status(job: Job, status: OrderStatus, progress: number, result: OrderResult | null): ClientMessage {
    return { type: "orderStatus", orderId: job.message.orderId, nodeId: this.nodeId, status, progress: round2(progress), result, reason: null };
  }
}

function sample(message: OrderMessage, sensing: SimSensing): SensedSample {
  const params = message.params;
  if (message.order === "followMac") return { levelDb: params.mac ? sensing.macLevelDbm(params.mac) : null, azimuthDeg: null, emitter: null };
  const [lowHz, highHz] = windowOf(message);
  const emitter = sensing.strongestBetween(lowHz, highHz);
  return { levelDb: emitter?.levelDb ?? null, azimuthDeg: emitter?.azimuthDeg ?? null, emitter };
}

function windowOf(message: OrderMessage): [number, number] {
  const params = message.params;
  if (message.order === "watchBand") return [params.lowHz ?? 0, params.highHz ?? 0];
  if (message.order === "captureIq") return around(params.centerHz, params.rateHz ?? WIFI_CHANNEL_SPAN_HZ);
  if (message.order === "decodeDroneId") return around(params.centerHz, DRONE_ID_SPAN_HZ);
  return around(params.freqHz, WIFI_CHANNEL_SPAN_HZ);
}

function around(centerHz: number | undefined, spanHz: number): [number, number] {
  const center = centerHz ?? 0;
  return [center - spanHz / 2, center + spanHz / 2];
}

function resultOf(message: OrderMessage, samples: SensedSample[], sensing: SimSensing, runMs: number): OrderResult {
  const levels = samples.map((entry) => entry.levelDb).filter((level): level is number => level !== null);
  const meanLevel = levels.length > 0 ? round1(levels.reduce((sum, level) => sum + level, 0) / levels.length) : null;
  const strongest = samples.map((entry) => entry.emitter).find((emitter) => emitter !== null) ?? null;
  switch (message.order) {
    case "watchBand":
    case "lockChannel":
      return { meanDb: meanLevel ?? round1(sensing.noiseDb), noiseDb: round1(sensing.noiseDb), heard: meanLevel !== null, peakHz: strongest?.freqHz ?? null };
    case "followMac": {
      const heardShare = samples.length > 0 ? levels.length / samples.length : 0;
      return { frames: Math.round(heardShare * FRAMES_PER_SECOND_HEARD * (runMs / 1000)), meanDbm: meanLevel };
    }
    case "bearingSweep": {
      const azimuths = samples.map((entry) => entry.azimuthDeg).filter((azimuth): azimuth is number => azimuth !== null);
      return { azimuthDeg: azimuths.length > 0 ? Math.round(circularMean(azimuths)) : null, sigmaDeg: azimuths.length > 0 ? 15 : null, peakDb: meanLevel };
    }
    case "identify":
      return { protocolId: strongest ? CANDIDATE_PROTOCOL[strongest.emission] : null, confidence: strongest ? 0.6 : 0, levelDb: meanLevel };
    case "captureIq": {
      const rateHz = message.params.rateHz ?? 0;
      const bytes = Math.round(rateHz * ((message.params.durationMs ?? 0) / 1000) * IQ_BYTES_PER_SAMPLE);
      return { bytes, format: "cs8", file: `capture-${message.orderId}.cs8`, heard: meanLevel !== null };
    }
    case "decodeDroneId":
      return { decoded: strongest?.uasId ? levels.length : 0, uasId: strongest?.uasId ?? null };
  }
}

function circularMean(degrees: number[]): number {
  const radians = degrees.map((degree) => (degree * Math.PI) / 180);
  const sin = radians.reduce((sum, angle) => sum + Math.sin(angle), 0);
  const cos = radians.reduce((sum, angle) => sum + Math.cos(angle), 0);
  return ((Math.atan2(sin, cos) * 180) / Math.PI + 360) % 360;
}

function round1(value: number): number {
  return Math.round(value * 10) / 10;
}

function round2(value: number): number {
  return Math.round(value * 100) / 100;
}
