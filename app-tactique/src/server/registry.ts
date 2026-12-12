import { acceptsRadioTasks, deduceAgentClass } from "../shared/agentClass.ts";
import type {
  AgentClass,
  Antenna,
  Caps,
  CapturePoint,
  HelloMessage,
  NodeKind,
  NodeState,
  PoseMessage,
  ServerMessage,
  TaskMessage,
  TaskMode,
} from "../shared/protocol.ts";
import type { Link } from "./link.ts";
import { CapturePointBook } from "./stations/capturePointBook.ts";
import type { StationIdentity } from "./stations/capturePointStore.ts";

export const OFFLINE_AFTER_MS = 6_000;
export const FORGET_OFFLINE_AFTER_MS = 60_000;

export type NodeRecord = {
  nodeId: string;
  name: string;
  kind: NodeKind;
  agentClass: AgentClass | null;
  caps: Caps;
  pairedWith: string | null;
  link: Link | null;
  pose: PoseMessage | null;
  poseReceivedAt: number | null;
  lastSeenAt: number;
  task: TaskMessage | null;
  taskSentAt: number;
  rssiDb: number | null;
  noiseFloorDb: number | null;
  amplitudeFloorDb: number | null;
  clockOffsetMs: number | null;
  isOnline: boolean;
  iqBytesWindow: { at: number; bytes: number }[];
};

export class NodeRegistry {
  private readonly records = new Map<string, NodeRecord>();

  constructor(readonly capturePoints: CapturePointBook = new CapturePointBook()) {}

  upsertFromHello(hello: HelloMessage, link: Link, now: number): NodeRecord {
    const existing = this.records.get(hello.nodeId);
    const record: NodeRecord = {
      nodeId: hello.nodeId,
      name: hello.name,
      kind: hello.kind,
      agentClass: deduceAgentClass(hello),
      caps: hello.caps ?? {},
      pairedWith: hello.pairedWith ?? null,
      link,
      pose: existing?.pose ?? null,
      poseReceivedAt: existing?.poseReceivedAt ?? null,
      lastSeenAt: now,
      task: null,
      taskSentAt: 0,
      rssiDb: existing?.rssiDb ?? null,
      noiseFloorDb: existing?.noiseFloorDb ?? null,
      amplitudeFloorDb: existing?.amplitudeFloorDb ?? null,
      clockOffsetMs: existing?.clockOffsetMs ?? null,
      isOnline: true,
      iqBytesWindow: [],
    };
    this.records.set(hello.nodeId, record);
    return record;
  }

  get(nodeId: string): NodeRecord | undefined {
    return this.records.get(nodeId);
  }

  all(): NodeRecord[] {
    return [...this.records.values()];
  }

  remove(nodeId: string): void {
    this.records.delete(nodeId);
  }

  removeWhere(predicate: (record: NodeRecord) => boolean): void {
    for (const record of this.all()) if (predicate(record)) this.records.delete(record.nodeId);
  }

  touch(nodeId: string, now: number): NodeRecord | undefined {
    const record = this.records.get(nodeId);
    if (!record) return undefined;
    record.lastSeenAt = now;
    record.isOnline = true;
    return record;
  }

  detachLink(link: Link): NodeRecord[] {
    const detached = this.all().filter((record) => record.link === link);
    for (const record of detached) {
      record.link = null;
      record.isOnline = false;
    }
    return detached;
  }

  refreshOnline(now: number): NodeRecord[] {
    const wentOffline: NodeRecord[] = [];
    for (const record of this.records.values()) {
      const isOnline = record.link !== null && now - record.lastSeenAt < OFFLINE_AFTER_MS;
      if (record.isOnline && !isOnline) wentOffline.push(record);
      record.isOnline = isOnline;
    }
    return wentOffline;
  }

  forgetSilent(now: number): NodeRecord[] {
    const forgotten = this.all().filter((record) => !record.isOnline && now - record.lastSeenAt > FORGET_OFFLINE_AFTER_MS);
    for (const record of forgotten) this.records.delete(record.nodeId);
    return forgotten;
  }

  noteSignalLevel(record: NodeRecord, levelDb: number, streamFloorDb: number | null): void {
    if (!Number.isFinite(levelDb)) return;
    if (typeof record.caps.calDbm === "number") {
      record.rssiDb = round1(levelDb + record.caps.calDbm);
      return;
    }
    const reference = record.noiseFloorDb;
    const isRebased = reference !== null && streamFloorDb !== null && Number.isFinite(streamFloorDb);
    record.rssiDb = round1(isRebased ? reference + (levelDb - streamFloorDb) : levelDb);
  }

  radioNodes(): NodeRecord[] {
    return this.all().filter((record) => acceptsRadioTasks(record.agentClass));
  }

  onlineMeasuringNodes(): NodeRecord[] {
    return this.radioNodes().filter((record) => record.isOnline && record.caps.external !== true);
  }

  effectivePose(record: NodeRecord): PoseMessage | null {
    const partnerPose = this.partnerPoseOf(record);
    const point = this.capturePoints.pointOf(record.nodeId);
    if (point) return poseAtCapturePoint(record, point, partnerPose);
    return partnerPose ?? record.pose;
  }

  effectiveAntenna(record: NodeRecord): Antenna | null {
    return this.capturePoints.pointOf(record.nodeId)?.antenna ?? record.caps.antenna ?? null;
  }

  effectiveCaps(record: NodeRecord): Caps {
    const antenna = this.capturePoints.pointOf(record.nodeId)?.antenna;
    return antenna ? { ...record.caps, antenna } : record.caps;
  }

  stationIdentity(record: NodeRecord): StationIdentity {
    return { name: record.name, agentClass: record.agentClass, sdr: record.caps.sdr ?? null };
  }

  private partnerPoseOf(record: NodeRecord): PoseMessage | null {
    if (!record.pairedWith) return null;
    return this.records.get(record.pairedWith)?.pose ?? null;
  }

  pairedRadioOf(phoneNodeId: string): NodeRecord | undefined {
    return this.radioNodes().find((record) => record.pairedWith === phoneNodeId);
  }

  sendTo(nodeId: string, message: ServerMessage): void {
    this.records.get(nodeId)?.link?.send(message);
  }

  assignTask(record: NodeRecord, task: TaskMessage, now: number): void {
    record.task = task;
    record.taskSentAt = now;
    record.link?.send(task);
  }

  currentMode(record: NodeRecord): TaskMode {
    return record.task?.mode ?? "scan";
  }

  recordIq(record: NodeRecord, bytes: number, now: number): void {
    record.iqBytesWindow.push({ at: now, bytes });
    record.iqBytesWindow = record.iqBytesWindow.filter((entry) => now - entry.at < 5_000);
  }

  toState(now: number): NodeState[] {
    return this.all()
      .filter((record) => record.kind !== "ui")
      .map((record) => this.describe(record, now));
  }

  private describe(record: NodeRecord, now: number): NodeState {
    const pose = this.effectivePose(record);
    const iqBytes = record.iqBytesWindow.reduce((sum, entry) => sum + entry.bytes, 0);
    return {
      nodeId: record.nodeId,
      name: record.name,
      kind: record.kind,
      lat: pose?.lat ?? null,
      lon: pose?.lon ?? null,
      altM: pose?.altM ?? null,
      headingDeg: pose?.headingDeg ?? null,
      pitchDeg: pose?.pitchDeg ?? null,
      lastSeenMs: Math.max(0, now - record.lastSeenAt),
      rssiDb: record.rssiDb,
      mode: this.currentMode(record),
      clockOffsetMs: record.clockOffsetMs,
      accM: pose?.accM ?? null,
      headingAccDeg: pose?.headingAccDeg ?? null,
      noiseFloorDb: record.noiseFloorDb ?? record.amplitudeFloorDb,
      online: record.isOnline,
      pairedWith: record.pairedWith,
      caps: this.effectiveCaps(record),
      isSimulated: record.link?.origin === "sim",
      lastPoseMs: record.poseReceivedAt === null ? null : Math.max(0, now - record.poseReceivedAt),
      aimAzimuthDeg: pose?.aimAzimuthDeg ?? pose?.headingDeg ?? null,
      taskCenterHz: record.task?.centerHz ?? null,
      iqBytesPerS: Math.round(iqBytes / 5),
      ...(record.agentClass ? { agentClass: record.agentClass } : {}),
      ...this.capturePointField(record),
    };
  }

  private capturePointField(record: NodeRecord): { capturePoint?: CapturePoint } {
    const point = this.capturePoints.pointOf(record.nodeId);
    return point ? { capturePoint: point } : {};
  }
}

function poseAtCapturePoint(record: NodeRecord, point: CapturePoint, partnerPose: PoseMessage | null): PoseMessage {
  const orientation = partnerPose ?? record.pose;
  const pointAim = partnerPose ? undefined : point.aimAzimuthDeg ?? undefined;
  return {
    type: "pose",
    nodeId: record.nodeId,
    t: point.markedT,
    lat: point.lat,
    lon: point.lon,
    altM: point.altM ?? undefined,
    accM: point.accM ?? undefined,
    headingDeg: pointAim ?? orientation?.headingDeg,
    pitchDeg: orientation?.pitchDeg,
    headingAccDeg: orientation?.headingAccDeg,
    aimAzimuthDeg: pointAim ?? orientation?.aimAzimuthDeg,
  };
}

function round1(value: number): number {
  return Math.round(value * 10) / 10;
}
