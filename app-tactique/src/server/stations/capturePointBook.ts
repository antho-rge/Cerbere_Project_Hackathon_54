import type { CapturePoint } from "../../shared/protocol.ts";
import { MemoryCapturePointStore, type CapturePointStore, type StationIdentity, type StoredCapturePoint } from "./capturePointStore.ts";

export class CapturePointBook {
  private readonly entries = new Map<string, StoredCapturePoint>();

  constructor(private readonly store: CapturePointStore = new MemoryCapturePointStore()) {
    for (const entry of store.load()) this.entries.set(entry.point.targetNodeId, entry);
  }

  pointOf(nodeId: string): CapturePoint | null {
    return this.entries.get(nodeId)?.point ?? null;
  }

  has(nodeId: string): boolean {
    return this.entries.has(nodeId);
  }

  all(): StoredCapturePoint[] {
    return [...this.entries.values()];
  }

  set(point: CapturePoint, station: StationIdentity | null): void {
    const previous = this.entries.get(point.targetNodeId)?.station;
    this.entries.set(point.targetNodeId, { point, station: station ?? previous ?? { name: null, agentClass: null, sdr: null } });
    this.persist();
  }

  clear(nodeId: string): boolean {
    const isRemoved = this.entries.delete(nodeId);
    if (isRemoved) this.persist();
    return isRemoved;
  }

  rememberStation(nodeId: string, station: StationIdentity): void {
    const entry = this.entries.get(nodeId);
    if (!entry || isSameStation(entry.station, station)) return;
    entry.station = station;
    this.persist();
  }

  private persist(): void {
    this.store.save(this.all());
  }
}

function isSameStation(a: StationIdentity, b: StationIdentity): boolean {
  return a.name === b.name && a.agentClass === b.agentClass && a.sdr === b.sdr;
}
