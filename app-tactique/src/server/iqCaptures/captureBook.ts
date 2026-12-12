import { bandOfFrequency } from "../../shared/bands.ts";
import { base64ToBytes } from "../../shared/codec.ts";
import { formatMhz } from "../../shared/bands.ts";
import type { CaptureMessage, CaptureRef, TrackState } from "../../shared/protocol.ts";
import type { EventLog } from "../events.ts";
import type { CaptureFiles } from "./captureFiles.ts";

export const MAX_CAPTURES = 300;
export const MAX_CAPTURE_TOTAL_BYTES = 300 * 1024 * 1024;
export const ATTACH_WINDOW_MS = 15_000;

export type CaptureLimits = { maxCount: number; maxBytes: number };

export type CaptureSource = { nodeId: string; name: string };

export class CaptureBook {
  private refs: CaptureRef[] = [];
  private readonly events: EventLog;
  private readonly files: CaptureFiles | null;
  private readonly limits: CaptureLimits;

  constructor(events: EventLog, files: CaptureFiles | null, limits: Partial<CaptureLimits> = {}) {
    this.events = events;
    this.files = files;
    this.limits = { maxCount: limits.maxCount ?? MAX_CAPTURES, maxBytes: limits.maxBytes ?? MAX_CAPTURE_TOTAL_BYTES };
    this.refs = files?.load() ?? [];
    this.enforceLimits();
  }

  add(message: CaptureMessage, source: CaptureSource, tracks: TrackState[], receivedAt: number): CaptureRef {
    const data = base64ToBytes(message.dataB64);
    const freqHz = message.freqHz ?? null;
    const trackId = attachTrack(tracks, freqHz ?? message.centerHz, receivedAt);
    const ref: CaptureRef = {
      captureId: message.captureId,
      nodeId: message.nodeId,
      t: message.t,
      centerHz: message.centerHz,
      rateHz: message.rateHz,
      format: message.format,
      freqHz,
      durationMs: message.durationMs ?? null,
      bytes: data.length,
      trackId,
      analysis: message.analysis ?? null,
    };
    this.refs = this.refs.filter((existing) => existing.captureId !== ref.captureId);
    this.refs.push(ref);
    this.files?.save(ref, data, message.note ?? null);
    this.enforceLimits();
    const where = trackId ? `, rattaché à la piste ${trackId}` : "";
    const what = ref.analysis ? ` : ${ref.analysis.label}` : "";
    this.events.add("info", `Extrait I/Q ${ref.captureId} reçu de ${source.name} (${formatMhz(freqHz ?? ref.centerHz)}, ${Math.round(ref.bytes / 1024)} Kio)${where}${what}`, {
      kind: "capture-received",
      trackId,
      nodeId: source.nodeId,
    });
    return ref;
  }

  list(trackId: string | null = null): CaptureRef[] {
    const refs = trackId ? this.refs.filter((ref) => ref.trackId === trackId) : this.refs;
    return [...refs].sort((a, b) => b.t - a.t);
  }

  get(captureId: string): CaptureRef | null {
    return this.refs.find((ref) => ref.captureId === captureId) ?? null;
  }

  countFor(trackId: string): number {
    let count = 0;
    for (const ref of this.refs) if (ref.trackId === trackId) count += 1;
    return count;
  }

  dataPath(captureId: string): string | null {
    return this.get(captureId) && this.files ? this.files.dataPath(captureId) : null;
  }

  metaPath(captureId: string): string | null {
    return this.get(captureId) && this.files ? this.files.metaPath(captureId) : null;
  }

  remove(captureId: string): boolean {
    const ref = this.get(captureId);
    if (!ref) return false;
    this.refs = this.refs.filter((existing) => existing.captureId !== captureId);
    this.files?.remove(captureId);
    this.events.add("info", `Extrait I/Q ${captureId} effacé`, { kind: "purge", trackId: ref.trackId, nodeId: ref.nodeId });
    return true;
  }

  totalBytes(): number {
    return this.refs.reduce((sum, ref) => sum + ref.bytes, 0);
  }

  private enforceLimits(): void {
    this.refs.sort((a, b) => a.t - b.t);
    let total = this.totalBytes();
    while (this.refs.length > this.limits.maxCount || (total > this.limits.maxBytes && this.refs.length > 0)) {
      const oldest = this.refs.shift()!;
      total -= oldest.bytes;
      this.files?.remove(oldest.captureId);
    }
  }
}

export function attachTrack(tracks: TrackState[], freqHz: number, at: number): string | null {
  const band = bandOfFrequency(freqHz);
  if (!band) return null;
  const candidates = tracks
    .filter((track) => bandOfFrequency(track.freqHz)?.bandId === band.bandId)
    .filter((track) => track.status !== "lost" || at - (track.lastSeenT ?? 0) <= ATTACH_WINDOW_MS)
    .map((track) => ({ track, gapHz: Math.abs(track.freqHz - freqHz), ageMs: Math.max(0, at - (track.lastSeenT ?? at)) }))
    .sort((a, b) => a.gapHz - b.gapHz || a.ageMs - b.ageMs);
  return candidates[0]?.track.trackId ?? null;
}
