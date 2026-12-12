import type { CaptureRef, TrackSample } from "../../shared/protocol.ts";
import { apiFetch, withToken } from "./token.ts";

export type Fetched<T> = { state: "pret"; value: T } | { state: "absent" } | { state: "erreur"; reason: string };

async function fetchJson<T>(path: string, pick: (body: unknown) => T): Promise<Fetched<T>> {
  try {
    const response = await apiFetch(path, { cache: "no-store" });
    if (response.status === 404 || response.status === 501) return { state: "absent" };
    if (!response.ok) return { state: "erreur", reason: `le serveur répond ${response.status}` };
    return { state: "pret", value: pick(await response.json()) };
  } catch (error) {
    return { state: "erreur", reason: error instanceof Error ? error.message : "réseau" };
  }
}

function arrayField<T>(body: unknown, field: string): T[] {
  const value = (body as Record<string, unknown> | null)?.[field];
  return Array.isArray(value) ? (value as T[]) : [];
}

export function fetchTrackHistory(trackId: string): Promise<Fetched<TrackSample[]>> {
  return fetchJson(`/api/tracks/${encodeURIComponent(trackId)}/history`, (body) => arrayField<TrackSample>(body, "samples"));
}

export function fetchTrackCaptures(trackId: string): Promise<Fetched<CaptureRef[]>> {
  return fetchJson(`/api/captures?trackId=${encodeURIComponent(trackId)}`, (body) => arrayField<CaptureRef>(body, "captures"));
}

export function captureDataUrl(captureId: string): string {
  return withToken(`/api/captures/${encodeURIComponent(captureId)}/data`);
}

export function captureMetaUrl(captureId: string): string {
  return withToken(`/api/captures/${encodeURIComponent(captureId)}/meta`);
}

export function formatBytes(bytes: number): string {
  if (bytes >= 1_048_576) return `${(bytes / 1_048_576).toFixed(1).replace(".", ",")} Mio`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} kio`;
  return `${bytes} o`;
}
