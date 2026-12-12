import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import type { CameraPost } from "../../shared/protocol.ts";
import { CAMERA_ID_PATTERN } from "../../shared/cameraInput.ts";

export const CAMERAS_FILE = "cameras.json";

export type CameraStore = {
  load(): CameraPost[];
  save(cameras: CameraPost[]): void;
};

export class MemoryCameraStore implements CameraStore {
  private cameras: CameraPost[] = [];

  load(): CameraPost[] {
    return structuredClone(this.cameras);
  }

  save(cameras: CameraPost[]): void {
    this.cameras = structuredClone(cameras);
  }
}

export class FileCameraStore implements CameraStore {
  constructor(private readonly path: string) {}

  load(): CameraPost[] {
    if (!existsSync(this.path)) return [];
    try {
      const parsed: unknown = JSON.parse(readFileSync(this.path, "utf8"));
      return Array.isArray(parsed) ? parsed.filter(isStoredCamera) : [];
    } catch {
      return [];
    }
  }

  save(cameras: CameraPost[]): void {
    mkdirSync(dirname(this.path), { recursive: true });
    const temporary = `${this.path}.tmp`;
    writeFileSync(temporary, `${JSON.stringify(cameras, null, 2)}\n`);
    renameSync(temporary, this.path);
  }
}

function isStoredCamera(value: unknown): value is CameraPost {
  if (typeof value !== "object" || value === null) return false;
  const camera = value as Partial<CameraPost>;
  return (
    typeof camera.cameraId === "string" &&
    CAMERA_ID_PATTERN.test(camera.cameraId) &&
    typeof camera.name === "string" &&
    Number.isFinite(camera.lat) &&
    Number.isFinite(camera.lon) &&
    Number.isFinite(camera.hfovDeg) &&
    Number.isFinite(camera.rangeM)
  );
}
