import { formatMhz } from "../../shared/bands.ts";
import type { DetectionSource, TrackState } from "../../shared/protocol.ts";
import { formatDistance, SIGNATURE_LABELS } from "../ui/format.ts";
import type { ThreatPrecision } from "../ui/symbols.ts";

export const PRECISE_CEP50_M = 60;
export const UNRESOLVED_CEP90_M = 500;

export const SOURCE_LABELS: Record<DetectionSource, string> = {
  sdr: "SDR",
  "wifi-ap": "Point d'accès Wi-Fi",
  "wifi-frame": "Trames Wi-Fi",
  remoteid: "Remote ID",
};

export function isPrecise(track: TrackState): boolean {
  return track.estimate !== null && track.estimate.cep50M <= PRECISE_CEP50_M && track.status !== "candidate";
}

export function isUnresolved(track: TrackState): boolean {
  return track.estimate !== null && track.estimate.cep90M > UNRESOLVED_CEP90_M;
}

export function precisionOf(track: TrackState): ThreatPrecision {
  if (isUnresolved(track)) return "non-resolue";
  return isPrecise(track) ? "precise" : "zone";
}

export function trackTitle(track: TrackState): string {
  if (track.label) return track.label;
  if (track.source === "wifi-ap" || track.source === "wifi-frame") return track.mac ? `Wi-Fi ${track.mac}` : SIGNATURE_LABELS.wifi;
  return `${SIGNATURE_LABELS[track.signature]} ${formatMhz(track.freqHz)}`;
}

export function precisionText(track: TrackState): string {
  const estimate = track.estimate;
  if (!estimate) return "position inconnue";
  const precision = precisionOf(track);
  if (precision === "non-resolue") return "position non résolue";
  return precision === "precise" ? `±${formatDistance(estimate.cep50M)}` : `zone ±${formatDistance(estimate.cep90M)}`;
}

export function seenByOf(track: TrackState): string[] {
  return [...new Set([...(track.detectedBy ?? []), ...track.confirmedBy])];
}
