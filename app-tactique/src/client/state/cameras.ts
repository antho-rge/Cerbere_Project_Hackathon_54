import { CAMERA_RANGE_M_RANGE } from "../../shared/cameraInput.ts";
import { bearingDeg, destination, distanceM } from "../../shared/geo.ts";
import type { CameraInput, CameraPost, TrackState } from "../../shared/protocol.ts";
import type { AppState } from "./appState.ts";

export type CameraPatch = Partial<Pick<CameraPost, "name" | "lat" | "lon" | "heightM" | "headingDeg" | "hfovDeg" | "rangeM" | "note">>;

export type CameraPreview = { cameraId: string; patch: CameraPatch; isHeld: boolean; sentAt: number | null };

export type CameraPlacement = { name: string; heightM: number | null; hfovDeg: number };

export type CameraWatcher = { trackId: string; distanceM: number; offAxisDeg: number };

export const CAMERA_FOV_PRESETS = [
  { label: "Téléphone à l'horizontale", hfovDeg: 65 },
  { label: "Téléphone à la verticale", hfovDeg: 37 },
] as const;

export const PREVIEW_PATIENCE_MS = 5_000;
const UNORIENTED_HANDLE_HEADING_DEG = 0;

export function serverCameras(state: AppState): CameraPost[] {
  return state.server?.cameras ?? [];
}

export function displayedCameras(state: AppState): CameraPost[] {
  const preview = state.cameraPreview;
  const cameras = serverCameras(state);
  if (!preview) return cameras;
  return cameras.map((camera) => (camera.cameraId === preview.cameraId ? { ...camera, ...preview.patch } : camera));
}

export function displayedCamera(state: AppState, cameraId: string | null): CameraPost | null {
  if (!cameraId) return null;
  return displayedCameras(state).find((camera) => camera.cameraId === cameraId) ?? null;
}

export function cameraWatchers(tracks: readonly TrackState[]): Map<string, CameraWatcher[]> {
  const watchers = new Map<string, CameraWatcher[]>();
  for (const track of tracks) {
    if (track.status === "lost") continue;
    for (const sighting of track.inViewOf ?? []) {
      const list = watchers.get(sighting.cameraId) ?? [];
      list.push({ trackId: track.trackId, distanceM: sighting.distanceM, offAxisDeg: sighting.offAxisDeg });
      watchers.set(sighting.cameraId, list);
    }
  }
  return watchers;
}

export function cameraInputFrom(camera: CameraPost, patch: CameraPatch): CameraInput {
  const merged = { ...camera, ...patch };
  return {
    cameraId: camera.cameraId,
    name: merged.name,
    lat: merged.lat,
    lon: merged.lon,
    ...Object.fromEntries(Object.entries(patch).filter(([key]) => !["name", "lat", "lon"].includes(key))),
  };
}

export function isPreviewSettled(preview: CameraPreview, camera: CameraPost | undefined, now: number): boolean {
  if (preview.isHeld) return false;
  if (!camera) return true;
  if (preview.sentAt !== null && now - preview.sentAt > PREVIEW_PATIENCE_MS) return true;
  return Object.entries(preview.patch).every(([key, value]) => isSameValue(camera[key as keyof CameraPost], value));
}

export function handlePoint(camera: CameraPost): { lat: number; lon: number } {
  return destination(camera.lat, camera.lon, camera.headingDeg ?? UNORIENTED_HANDLE_HEADING_DEG, camera.rangeM);
}

export function aimFromPoint(camera: Pick<CameraPost, "lat" | "lon">, lat: number, lon: number): { headingDeg: number; rangeM: number } {
  const range = distanceM(camera.lat, camera.lon, lat, lon);
  const rangeM = Math.round(Math.min(CAMERA_RANGE_M_RANGE.max, Math.max(CAMERA_RANGE_M_RANGE.min, range)));
  const headingDeg = Math.round(bearingDeg(camera.lat, camera.lon, lat, lon) * 10) / 10;
  return { headingDeg: headingDeg >= 360 ? 0 : headingDeg, rangeM };
}

export function cameraStatusText(camera: CameraPost, watchers: readonly CameraWatcher[]): string {
  if (watchers.length > 0) return `${watchers.length} piste${watchers.length > 1 ? "s" : ""} dans le champ`;
  if (camera.headingDeg === null) return "orientation à régler";
  return "";
}

function isSameValue(a: unknown, b: unknown): boolean {
  if (typeof a === "number" && typeof b === "number") return Math.abs(a - b) < 1e-6;
  return a === b;
}
