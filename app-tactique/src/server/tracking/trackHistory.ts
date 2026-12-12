import type { TrackSample, TrackState } from "../../shared/protocol.ts";

export const HISTORY_MAX_SAMPLES = 2_400;
export const HISTORY_KEEP_AFTER_LOSS_MS = 15 * 60_000;
export const FUSION_SAMPLE_NODE = "fusion";

export type LevelReading = { nodeId: string; at: number; rssiDb: number | null; snrDb: number | null; rangeM: number | null };

type Entry = { samples: TrackSample[]; lastAtByNode: Map<string, number>; lastSeenAt: number; isLive: boolean };

export class TrackHistoryBook {
  private readonly entries = new Map<string, Entry>();

  record(now: number, track: TrackState, readings: LevelReading[]): void {
    const entry = this.entryOf(track.trackId);
    entry.isLive = track.status !== "lost";
    entry.lastSeenAt = now;
    for (const reading of readings) {
      if ((entry.lastAtByNode.get(reading.nodeId) ?? -Infinity) >= reading.at) continue;
      entry.lastAtByNode.set(reading.nodeId, reading.at);
      this.push(entry, { t: reading.at, nodeId: reading.nodeId, rssiDb: reading.rssiDb, snrDb: reading.snrDb, rangeM: reading.rangeM, lat: null, lon: null, errorM: null });
    }
    const estimate = track.estimate;
    if (estimate && entry.isLive) {
      this.push(entry, {
        t: now,
        nodeId: FUSION_SAMPLE_NODE,
        rssiDb: null,
        snrDb: null,
        rangeM: null,
        lat: round6(estimate.lat),
        lon: round6(estimate.lon),
        errorM: track.errorM ?? null,
      });
    }
  }

  prune(now: number, liveTrackIds: Set<string>): void {
    for (const [trackId, entry] of this.entries) {
      if (liveTrackIds.has(trackId)) continue;
      entry.isLive = false;
      if (now - entry.lastSeenAt > HISTORY_KEEP_AFTER_LOSS_MS) this.entries.delete(trackId);
    }
  }

  samples(trackId: string): TrackSample[] | null {
    const entry = this.entries.get(trackId);
    return entry ? [...entry.samples] : null;
  }

  reset(): void {
    this.entries.clear();
  }

  private entryOf(trackId: string): Entry {
    const existing = this.entries.get(trackId);
    if (existing) return existing;
    const entry: Entry = { samples: [], lastAtByNode: new Map(), lastSeenAt: 0, isLive: true };
    this.entries.set(trackId, entry);
    return entry;
  }

  private push(entry: Entry, sample: TrackSample): void {
    entry.samples.push(sample);
    if (entry.samples.length > HISTORY_MAX_SAMPLES) entry.samples.splice(0, entry.samples.length - HISTORY_MAX_SAMPLES);
  }
}

function round6(value: number): number {
  return Math.round(value * 1e6) / 1e6;
}
