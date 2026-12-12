import { appendFileSync, existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import type { DroneRecord } from "../../shared/protocol.ts";
import type { ProtocolEvidence } from "../catalogue/identifyProtocol.ts";

export type StoredDrone = { record: DroneRecord; customName: string | null; evidence: ProtocolEvidence };

export type DroneStore = {
  load(): StoredDrone[];
  save(drones: StoredDrone[]): void;
  remove(droneIds: string[]): void;
  clear(): void;
};

type StoreLine =
  | { kind: "drone"; t: number; drone: StoredDrone }
  | { kind: "remove"; t: number; droneId: string }
  | { kind: "clear"; t: number };

export class MemoryDroneStore implements DroneStore {
  private readonly drones = new Map<string, StoredDrone>();

  load(): StoredDrone[] {
    return [...this.drones.values()].map((drone) => structuredClone(drone));
  }

  save(drones: StoredDrone[]): void {
    for (const drone of drones) this.drones.set(drone.record.droneId, structuredClone(drone));
  }

  remove(droneIds: string[]): void {
    for (const droneId of droneIds) this.drones.delete(droneId);
  }

  clear(): void {
    this.drones.clear();
  }
}

export class FileDroneStore implements DroneStore {
  private readonly path: string;

  constructor(path: string) {
    this.path = path;
  }

  load(): StoredDrone[] {
    if (!existsSync(this.path)) return [];
    const folded = foldLines(readFileSync(this.path, "utf8"));
    this.compact(folded);
    return folded;
  }

  save(drones: StoredDrone[]): void {
    this.append(drones.map((drone) => ({ kind: "drone", t: Date.now(), drone })));
  }

  remove(droneIds: string[]): void {
    this.append(droneIds.map((droneId) => ({ kind: "remove", t: Date.now(), droneId })));
  }

  clear(): void {
    this.ensureDirectory();
    writeFileSync(this.path, "");
  }

  private append(lines: StoreLine[]): void {
    if (lines.length === 0) return;
    this.ensureDirectory();
    appendFileSync(this.path, lines.map((line) => `${JSON.stringify(line)}\n`).join(""));
  }

  private compact(drones: StoredDrone[]): void {
    const temporary = `${this.path}.tmp`;
    writeFileSync(temporary, drones.map((drone) => `${JSON.stringify({ kind: "drone", t: drone.record.lastSeenT, drone })}\n`).join(""));
    renameSync(temporary, this.path);
  }

  private ensureDirectory(): void {
    mkdirSync(dirname(this.path), { recursive: true });
  }
}

export function foldLines(content: string): StoredDrone[] {
  const drones = new Map<string, StoredDrone>();
  for (const text of content.split("\n")) {
    const line = parseLine(text);
    if (!line) continue;
    if (line.kind === "clear") drones.clear();
    if (line.kind === "remove") drones.delete(line.droneId);
    if (line.kind === "drone") drones.set(line.drone.record.droneId, line.drone);
  }
  return [...drones.values()];
}

function parseLine(text: string): StoreLine | null {
  if (text.trim().length === 0) return null;
  try {
    const line = JSON.parse(text) as StoreLine;
    if (line.kind === "clear") return line;
    if (line.kind === "remove" && typeof line.droneId === "string") return line;
    if (line.kind === "drone" && typeof line.drone?.record?.droneId === "string" && line.drone.evidence) return line;
    return null;
  } catch {
    return null;
  }
}
