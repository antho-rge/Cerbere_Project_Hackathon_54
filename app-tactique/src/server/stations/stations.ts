import { acceptsRadioTasks } from "../../shared/agentClass.ts";
import type { StationInfo } from "../../shared/protocol.ts";
import type { NodeRecord, NodeRegistry } from "../registry.ts";
import type { StoredCapturePoint } from "./capturePointStore.ts";

export function listStations(registry: NodeRegistry): StationInfo[] {
  const book = registry.capturePoints;
  const known = registry.all().filter((record) => acceptsRadioTasks(record.agentClass) || book.has(record.nodeId));
  const knownIds = new Set(known.map((record) => record.nodeId));
  const storedOnly = book.all().filter((entry) => !knownIds.has(entry.point.targetNodeId));
  return [...known.map((record) => liveStation(record, registry)), ...storedOnly.map(storedStation)].sort(byOnlineThenName);
}

function liveStation(record: NodeRecord, registry: NodeRegistry): StationInfo {
  return {
    nodeId: record.nodeId,
    name: record.name,
    agentClass: record.agentClass,
    sdr: record.caps.sdr ?? null,
    isOnline: record.isOnline,
    capturePoint: registry.capturePoints.pointOf(record.nodeId),
  };
}

function storedStation(entry: StoredCapturePoint): StationInfo {
  return {
    nodeId: entry.point.targetNodeId,
    name: entry.station.name ?? entry.point.targetNodeId,
    agentClass: entry.station.agentClass,
    sdr: entry.station.sdr,
    isOnline: false,
    capturePoint: entry.point,
  };
}

function byOnlineThenName(a: StationInfo, b: StationInfo): number {
  if (a.isOnline !== b.isOnline) return a.isOnline ? -1 : 1;
  return a.name.localeCompare(b.name, "fr");
}
