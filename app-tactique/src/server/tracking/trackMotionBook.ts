import { fromLocal, makeLocalFrame, toLocal, type LocalFrame } from "../../shared/geo.ts";
import type { TrackState } from "../../shared/protocol.ts";
import { DisplacementWindow } from "./displacement.ts";
import { MotionFilter } from "./motionFilter.ts";
import { extendTrail } from "./trackTrail.ts";

export type SmoothedMotion = { lat: number; lon: number; speedMs: number | null; courseDeg: number | null };

type Entry = { frame: LocalFrame; filter: MotionFilter; window: DisplacementWindow; trail: [number, number][]; motion: SmoothedMotion | null };

export class TrackMotionBook {
  private readonly entries = new Map<string, Entry>();
  isSmoothingPosition = false;

  update(now: number, tracks: TrackState[]): void {
    const alive = new Set(tracks.map((track) => track.trackId));
    for (const trackId of this.entries.keys()) if (!alive.has(trackId)) this.entries.delete(trackId);
    for (const track of tracks) this.updateTrack(now, track);
  }

  decorate(track: TrackState): TrackState {
    const entry = this.entries.get(track.trackId);
    const motion = entry?.motion ?? null;
    const isLive = track.status !== "lost";
    const estimate =
      track.estimate && motion && this.isSmoothingPosition ? { ...track.estimate, lat: motion.lat, lon: motion.lon } : track.estimate;
    return {
      ...track,
      estimate,
      trail: entry ? [...entry.trail] : [],
      speedMs: isLive ? (motion?.speedMs ?? null) : null,
      courseDeg: isLive ? (motion?.courseDeg ?? null) : null,
    };
  }

  reset(): void {
    this.entries.clear();
  }

  private updateTrack(now: number, track: TrackState): void {
    const estimate = track.estimate;
    const existing = this.entries.get(track.trackId);
    if (track.status === "lost") return;
    if (!estimate) {
      existing?.filter.reset();
      existing?.window.clear();
      if (existing) existing.motion = null;
      return;
    }
    const entry = existing ?? this.open(track.trackId, estimate.lat, estimate.lon);
    const local = toLocal(entry.frame, estimate.lat, estimate.lon);
    const motion = entry.filter.update(now, local.x, local.y, estimate.cep50M);
    const smoothed = fromLocal(entry.frame, motion.x, motion.y);
    const isAmbiguous = estimate.isMultimodal === true;
    if (isAmbiguous) entry.window.clear();
    else entry.window.add(now, motion.x, motion.y);
    const displacement = entry.window.measure(estimate.cep50M);
    entry.motion = { lat: smoothed.lat, lon: smoothed.lon, speedMs: displacement.speedMs, courseDeg: displacement.courseDeg };
    extendTrail(entry.trail, smoothed.lat, smoothed.lon);
  }

  private open(trackId: string, lat: number, lon: number): Entry {
    const entry: Entry = { frame: makeLocalFrame(lat, lon), filter: new MotionFilter(), window: new DisplacementWindow(), trail: [], motion: null };
    this.entries.set(trackId, entry);
    return entry;
  }
}
