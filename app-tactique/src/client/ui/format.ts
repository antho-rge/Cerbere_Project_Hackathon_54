import type { NodeState, Signature, TaskMode } from "../../shared/protocol.ts";

export const MODE_LABELS: Record<TaskMode, string> = { scan: "SCAN", amplitude: "AMPL", iq: "I/Q" };

export const SIGNATURE_LABELS: Record<Signature, string> = {
  elrs: "ELRS",
  crossfire: "Crossfire",
  dji: "DJI",
  wifi: "Wi-Fi",
  "analog-video": "Vidéo analogique",
  unknown: "Inconnu",
};

export const KIND_LABELS: Record<NodeState["kind"], string> = {
  phone: "Téléphone",
  sdr: "RTL-SDR",
  central: "Central",
  sim: "Simulé",
  ui: "Écran",
};

export function formatDeg(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "--";
  return `${value.toFixed(digits).replace(".", ",")}°`;
}

export function formatAzimuth(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "---";
  return Math.round(((value % 360) + 360) % 360).toString().padStart(3, "0");
}

export function formatDistance(meters: number | null | undefined): string {
  if (meters === null || meters === undefined || !Number.isFinite(meters)) return "--";
  if (meters >= 10_000) return `${Math.round(meters / 1000)}\u00a0km`;
  if (meters >= 1000) return `${(meters / 1000).toFixed(1).replace(".", ",")}\u00a0km`;
  if (meters >= 100) return `${Math.round(meters / 10) * 10}\u00a0m`;
  return `${Math.round(meters)}\u00a0m`;
}

export function formatDb(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "--";
  return `${value.toFixed(0)}`;
}

export function formatAge(ms: number): string {
  if (ms < 1500) return "à l'instant";
  if (ms < 60_000) return `il y a ${Math.round(ms / 1000)} s`;
  if (ms < 3_600_000) return `il y a ${Math.round(ms / 60_000)} min`;
  return "il y a longtemps";
}

export function formatClock(t: number): string {
  return new Date(t).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function formatMs(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "--";
  return `${value >= 0 ? "+" : ""}${Math.round(value)} ms`;
}

export type Freshness = "frais" | "tiede" | "perdu";

export function freshnessOf(node: NodeState): Freshness {
  if (node.online === false || node.lastSeenMs > 15_000) return "perdu";
  if (node.lastSeenMs > 4_000) return "tiede";
  return "frais";
}

const LONG_LOST_MS = 120_000;

export function isLongLost(node: NodeState): boolean {
  return freshnessOf(node) === "perdu" && node.lastSeenMs > LONG_LOST_MS;
}

export function signalBars(node: NodeState): number {
  if (node.rssiDb === null) return 0;
  const snr = node.rssiDb - (node.noiseFloorDb ?? -95);
  return [3, 8, 14, 20, 28].filter((threshold) => snr >= threshold).length;
}

export function formatStamp(t: number, nowT: number = Date.now()): string {
  const date = new Date(t);
  const isToday = date.toDateString() === new Date(nowT).toDateString();
  const time = formatClock(t);
  return isToday ? time : `${date.toLocaleDateString("fr-FR", { day: "2-digit", month: "2-digit" })} ${time}`;
}

export function formatCoordinates(lat: number, lon: number): string {
  return `${lat.toFixed(5).replace(".", ",")} N  ${lon.toFixed(5).replace(".", ",")} E`;
}
