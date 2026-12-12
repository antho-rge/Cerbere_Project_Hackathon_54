import { describeOffAxis, isInField, measureFromCamera, type CameraMeasure } from "../../shared/cameraGeometry.ts";
import type { CameraPost, CameraSighting, TrackState } from "../../shared/protocol.ts";
import type { EventLog } from "../events.ts";

export const CAMERA_ENTER_MS = 2_000;
export const CAMERA_LEAVE_MS = 3_000;
export const CAMERA_ENTER_KIND = "camera-enter";
export const CAMERA_LEAVE_KIND = "camera-leave";

type Pairing = { isInView: boolean; changingSince: number | null; last: CameraMeasure | null };

export class CameraWatch {
  private readonly pairings = new Map<string, Map<string, Pairing>>();

  constructor(private readonly events: EventLog) {}

  observe(now: number, tracks: TrackState[], cameras: CameraPost[]): void {
    this.forgetMissing(tracks, cameras);
    for (const track of tracks) {
      for (const camera of cameras) this.observePair(now, track, camera);
    }
  }

  sightingsOf(trackId: string): CameraSighting[] {
    const byCamera = this.pairings.get(trackId);
    if (!byCamera) return [];
    const sightings: CameraSighting[] = [];
    for (const [cameraId, pairing] of byCamera) {
      if (!pairing.isInView || !pairing.last) continue;
      sightings.push({ cameraId, distanceM: Math.round(pairing.last.distanceM), offAxisDeg: Math.round(pairing.last.offAxisDeg) || 0 });
    }
    return sightings.sort((a, b) => a.distanceM - b.distanceM);
  }

  decorate(track: TrackState): TrackState {
    return { ...track, inViewOf: this.sightingsOf(track.trackId) };
  }

  reset(): void {
    this.pairings.clear();
  }

  private observePair(now: number, track: TrackState, camera: CameraPost): void {
    const estimate = track.status === "lost" ? null : track.estimate;
    const measure = estimate ? measureFromCamera(camera, estimate.lat, estimate.lon) : null;
    const isInside = isInField(camera, measure);
    const pairing = this.pairingOf(track.trackId, camera.cameraId);
    if (measure) pairing.last = measure;
    if (isInside === pairing.isInView) {
      pairing.changingSince = null;
      return;
    }
    pairing.changingSince ??= now;
    if (now - pairing.changingSince < (isInside ? CAMERA_ENTER_MS : CAMERA_LEAVE_MS)) return;
    pairing.isInView = isInside;
    pairing.changingSince = null;
    this.report(track.trackId, camera, pairing);
  }

  private report(trackId: string, camera: CameraPost, pairing: Pairing): void {
    if (pairing.isInView && pairing.last) {
      const where = `${Math.round(pairing.last.distanceM)} m, ${describeOffAxis(pairing.last.offAxisDeg)}`;
      this.events.add("info", `Piste ${trackId} entre dans le champ de la caméra ${camera.name} (${where})`, { kind: CAMERA_ENTER_KIND, trackId });
      return;
    }
    this.events.add("info", `Piste ${trackId} sort du champ de la caméra ${camera.name}`, { kind: CAMERA_LEAVE_KIND, trackId });
  }

  private pairingOf(trackId: string, cameraId: string): Pairing {
    let byCamera = this.pairings.get(trackId);
    if (!byCamera) {
      byCamera = new Map();
      this.pairings.set(trackId, byCamera);
    }
    let pairing = byCamera.get(cameraId);
    if (!pairing) {
      pairing = { isInView: false, changingSince: null, last: null };
      byCamera.set(cameraId, pairing);
    }
    return pairing;
  }

  private forgetMissing(tracks: TrackState[], cameras: CameraPost[]): void {
    const trackIds = new Set(tracks.map((track) => track.trackId));
    const cameraIds = new Set(cameras.map((camera) => camera.cameraId));
    for (const [trackId, byCamera] of this.pairings) {
      if (!trackIds.has(trackId)) {
        this.pairings.delete(trackId);
        continue;
      }
      for (const cameraId of byCamera.keys()) if (!cameraIds.has(cameraId)) byCamera.delete(cameraId);
    }
  }
}
