import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import type { AgentClass, CapturePoint } from "../../shared/protocol.ts";

export const CAPTURE_POINTS_FILE = "points-de-capture.json";

export type StationIdentity = { name: string | null; agentClass: AgentClass | null; sdr: string | null };

export type StoredCapturePoint = { point: CapturePoint; station: StationIdentity };

export type CapturePointStore = {
  load(): StoredCapturePoint[];
  save(entries: StoredCapturePoint[]): void;
};

export class MemoryCapturePointStore implements CapturePointStore {
  private entries: StoredCapturePoint[] = [];

  load(): StoredCapturePoint[] {
    return structuredClone(this.entries);
  }

  save(entries: StoredCapturePoint[]): void {
    this.entries = structuredClone(entries);
  }
}

export class FileCapturePointStore implements CapturePointStore {
  constructor(private readonly path: string) {}

  load(): StoredCapturePoint[] {
    if (!existsSync(this.path)) return [];
    try {
      const parsed: unknown = JSON.parse(readFileSync(this.path, "utf8"));
      return Array.isArray(parsed) ? parsed.filter(isStoredCapturePoint) : [];
    } catch {
      return [];
    }
  }

  save(entries: StoredCapturePoint[]): void {
    mkdirSync(dirname(this.path), { recursive: true });
    const temporary = `${this.path}.tmp`;
    writeFileSync(temporary, `${JSON.stringify(entries, null, 2)}\n`);
    renameSync(temporary, this.path);
  }
}

function isStoredCapturePoint(value: unknown): value is StoredCapturePoint {
  if (typeof value !== "object" || value === null) return false;
  const entry = value as Partial<StoredCapturePoint>;
  const point = entry.point;
  return (
    typeof point?.targetNodeId === "string" &&
    typeof point.name === "string" &&
    Number.isFinite(point.lat) &&
    Number.isFinite(point.lon) &&
    typeof entry.station === "object" &&
    entry.station !== null
  );
}
