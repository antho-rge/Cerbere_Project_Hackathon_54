import { CAMERA_DEFAULT_HFOV_DEG, CAMERA_DEFAULT_RANGE_M, CAMERA_MAX_COUNT, type CameraInput, type CameraPost } from "../../shared/protocol.ts";
import { checkCameraInput } from "../../shared/cameraInput.ts";
import { cameraIdFromName, freeCameraId } from "./cameraIds.ts";
import { MemoryCameraStore, type CameraStore } from "./cameraStore.ts";

export type CameraChange = { ok: true; camera: CameraPost; previous: CameraPost | null } | { ok: false; reason: string };

export type CameraReplacement = { ok: true; cameras: CameraPost[] } | { ok: false; reason: string };

export class CameraBook {
  private readonly cameras = new Map<string, CameraPost>();

  constructor(private readonly store: CameraStore = new MemoryCameraStore()) {
    for (const camera of store.load().slice(0, CAMERA_MAX_COUNT)) this.cameras.set(camera.cameraId, camera);
  }

  all(): CameraPost[] {
    return sortByName([...this.cameras.values()]);
  }

  get(cameraId: string): CameraPost | null {
    return this.cameras.get(cameraId) ?? null;
  }

  set(value: unknown, now: number): CameraChange {
    const checked = checkCameraInput(value);
    if (!checked.ok) return checked;
    const input = checked.input;
    const previous = input.cameraId ? (this.cameras.get(input.cameraId) ?? null) : null;
    if (!previous && this.cameras.size >= CAMERA_MAX_COUNT) return { ok: false, reason: `${CAMERA_MAX_COUNT} caméras au plus` };
    const cameraId = previous?.cameraId ?? input.cameraId ?? freeCameraId(cameraIdFromName(input.name), (id) => this.cameras.has(id));
    const camera = buildCamera(input, previous, cameraId, now);
    this.cameras.set(cameraId, camera);
    this.persist();
    return { ok: true, camera, previous };
  }

  remove(cameraId: string): CameraPost | null {
    const camera = this.cameras.get(cameraId) ?? null;
    if (!camera) return null;
    this.cameras.delete(cameraId);
    this.persist();
    return camera;
  }

  replaceAll(values: unknown, now: number): CameraReplacement {
    if (!Array.isArray(values)) return { ok: false, reason: "liste de caméras attendue" };
    if (values.length > CAMERA_MAX_COUNT) return { ok: false, reason: `${CAMERA_MAX_COUNT} caméras au plus` };
    const next = new Map<string, CameraPost>();
    for (const [index, value] of values.entries()) {
      const checked = checkCameraInput(value);
      if (!checked.ok) return { ok: false, reason: `caméra ${index + 1} : ${checked.reason}` };
      const input = checked.input;
      if (input.cameraId && next.has(input.cameraId)) return { ok: false, reason: `caméra ${index + 1} : identifiant ${input.cameraId} en double` };
      const cameraId = input.cameraId ?? freeCameraId(cameraIdFromName(input.name), (id) => next.has(id) || values.some((other) => isExplicitId(other, id)));
      next.set(cameraId, buildCamera(input, this.cameras.get(cameraId) ?? null, cameraId, now));
    }
    this.cameras.clear();
    for (const [cameraId, camera] of next) this.cameras.set(cameraId, camera);
    this.persist();
    return { ok: true, cameras: this.all() };
  }

  private persist(): void {
    this.store.save(this.all());
  }
}

function buildCamera(input: CameraInput, previous: CameraPost | null, cameraId: string, now: number): CameraPost {
  return {
    cameraId,
    name: input.name,
    lat: input.lat,
    lon: input.lon,
    heightM: input.heightM !== undefined ? input.heightM : (previous?.heightM ?? null),
    headingDeg: input.headingDeg !== undefined ? input.headingDeg : (previous?.headingDeg ?? null),
    hfovDeg: input.hfovDeg ?? previous?.hfovDeg ?? CAMERA_DEFAULT_HFOV_DEG,
    rangeM: input.rangeM ?? previous?.rangeM ?? CAMERA_DEFAULT_RANGE_M,
    note: input.note !== undefined ? input.note : (previous?.note ?? null),
    updatedT: now,
  };
}

function isExplicitId(value: unknown, cameraId: string): boolean {
  return typeof value === "object" && value !== null && (value as { cameraId?: unknown }).cameraId === cameraId;
}

function sortByName(cameras: CameraPost[]): CameraPost[] {
  return cameras.sort((a, b) => a.name.localeCompare(b.name, "fr", { numeric: true }) || a.cameraId.localeCompare(b.cameraId));
}
