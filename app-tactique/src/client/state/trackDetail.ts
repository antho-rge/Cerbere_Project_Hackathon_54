import type { DroneRecord, SignalAnalysis, SignalFamily, TrackSample, TrackState } from "../../shared/protocol.ts";
import type { CatalogueEntry } from "./catalogue.ts";

export const FAMILY_TEXT: Record<SignalFamily, string> = {
  "dji-ocusync": "OFDM de type DJI OcuSync",
  wifi: "Wi-Fi",
  "analog-video": "vidéo analogique",
  "fhss-chirp": "saut de fréquence à chirp (type LoRa, ELRS)",
  "fhss-fsk": "saut de fréquence FSK",
  ofdm: "OFDM",
  unknown: "forme non reconnue",
};

export const FAMILY_NOTICE = "Famille de signal mesurée : elle dit à quoi ressemble l'émission, pas quel modèle l'émet.";

export type IdentitySource = { text: string; isModelKnown: boolean };

export function identitySource(track: TrackState, drone: DroneRecord | null): IdentitySource | null {
  const vendor = track.vendor ?? drone?.vendor ?? null;
  const model = track.model ?? drone?.model ?? null;
  const uasId = track.uasId ?? drone?.identifiers.uasId ?? null;
  const ssid = track.ssid ?? drone?.identifiers.ssid ?? null;
  const mac = track.mac ?? drone?.identifiers.mac ?? null;
  if (!vendor && !model) return null;
  const isModelKnown = Boolean(model);
  if (uasId && model) return { text: "numéro de série Remote ID, préfixe du constructeur", isModelKnown };
  if (ssid && model) return { text: `nom de réseau Wi-Fi « ${ssid} »`, isModelKnown };
  if (mac && !model) return { text: "préfixe de l'adresse MAC, constructeur seulement", isModelKnown };
  if (uasId) return { text: "numéro de série Remote ID", isModelKnown };
  return { text: "annoncé par le poste", isModelKnown };
}

export function linkedDrone(track: TrackState, drones: readonly DroneRecord[]): DroneRecord | null {
  return drones.find((drone) => drone.trackIds.includes(track.trackId)) ?? null;
}

const decimal = (value: number, digits: number) => value.toFixed(digits).replace(".", ",");

type Row = [string, string];

function present<T>(value: T | null | undefined): value is T {
  return value !== null && value !== undefined && (typeof value !== "number" || Number.isFinite(value));
}

export function analysisRows(analysis: SignalAnalysis): Row[] {
  const rows: (Row | null)[] = [
    present(analysis.modulation) && analysis.modulation !== "unknown" ? ["Modulation", analysis.modulation.replace("_", " ").toUpperCase()] : null,
    present(analysis.occupiedBwHz) ? ["Largeur occupée", `${decimal(analysis.occupiedBwHz / 1e6, 1)} MHz`] : null,
    present(analysis.subcarrierHz) ? ["Sous-porteuses", `${decimal(analysis.subcarrierHz / 1e3, analysis.subcarrierHz % 1000 === 0 ? 0 : 1)} kHz`] : null,
    present(analysis.symbolUs) ? ["Symbole", `${decimal(analysis.symbolUs, 1)} µs`] : null,
    present(analysis.cpRatio) ? ["Préfixe cyclique", `${Math.round(analysis.cpRatio * 100)} %`] : null,
    present(analysis.dutyCycle) ? ["Occupation du temps", `${Math.round(analysis.dutyCycle * 100)} %`] : null,
    present(analysis.burstMs) ? ["Rafales", `${decimal(analysis.burstMs, 1)} ms`] : null,
    present(analysis.burstPeriodMs) ? ["Période", `${decimal(analysis.burstPeriodMs, 1)} ms`] : null,
    present(analysis.hopRateHz) ? ["Sauts", `${Math.round(analysis.hopRateHz)} par seconde`] : null,
    present(analysis.paprDb) ? ["Crête / moyenne", `${decimal(analysis.paprDb, 1)} dB`] : null,
    present(analysis.videoStandard) ? ["Norme vidéo", analysis.videoStandard] : null,
    present(analysis.channel) ? ["Canal", analysis.channel] : null,
    present(analysis.sampleRateHz) ? ["Échantillonnage", `${decimal(analysis.sampleRateHz / 1e6, 1)} Méch/s`] : null,
    present(analysis.durationMs) ? ["Durée analysée", `${decimal(analysis.durationMs, analysis.durationMs < 10 ? 1 : 0)} ms`] : null,
  ];
  return rows.filter((row): row is Row => row !== null);
}

const COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSO", "SO", "OSO", "O", "ONO", "NO", "NNO"];

export function compassPoint(deg: number): string {
  return COMPASS[Math.round((((deg % 360) + 360) % 360) / 22.5) % 16]!;
}

export function motionText(track: Pick<TrackState, "speedMs" | "courseDeg">): string | null {
  const speed = track.speedMs;
  if (!present(speed)) return null;
  if (speed < 0.5) return "immobile";
  const course = track.courseDeg;
  const speedText = `${speed < 10 ? decimal(speed, 1) : Math.round(speed)} m/s`;
  if (!present(course)) return speedText;
  return `${speedText} vers ${String(Math.round(((course % 360) + 360) % 360)).padStart(3, "0")}° ${compassPoint(course)}`;
}

export type SeriesPoint = { t: number; value: number };
export type NodeSeries = { nodeId: string; rssi: SeriesPoint[]; range: SeriesPoint[] };
export type HistorySeries = { nodes: NodeSeries[]; t0: number; t1: number; rssi: [number, number] | null; range: [number, number] | null };

function extent(values: number[]): [number, number] | null {
  if (values.length === 0) return null;
  let low = Math.min(...values);
  let high = Math.max(...values);
  if (high - low < 1) {
    low -= 1;
    high += 1;
  }
  return [low, high];
}

export function historySeries(samples: readonly TrackSample[]): HistorySeries | null {
  if (samples.length === 0) return null;
  const sorted = [...samples].sort((a, b) => a.t - b.t);
  const byNode = new Map<string, NodeSeries>();
  for (const sample of sorted) {
    const series = byNode.get(sample.nodeId) ?? { nodeId: sample.nodeId, rssi: [], range: [] };
    byNode.set(sample.nodeId, series);
    if (present(sample.rssiDb)) series.rssi.push({ t: sample.t, value: sample.rssiDb });
    if (present(sample.rangeM)) series.range.push({ t: sample.t, value: sample.rangeM });
  }
  const nodes = [...byNode.values()].filter((series) => series.rssi.length + series.range.length > 0);
  if (nodes.length === 0) return null;
  return {
    nodes,
    t0: sorted[0]!.t,
    t1: sorted[sorted.length - 1]!.t,
    rssi: extent(nodes.flatMap((series) => series.rssi.map((point) => point.value))),
    range: extent(nodes.flatMap((series) => series.range.map((point) => point.value))),
  };
}

type CatalogueBand = { basMHz?: number; hautMHz?: number };
type CatalogueShape = CatalogueEntry & { signature?: string; bandes?: CatalogueBand[] };

export function catalogueCandidates(track: TrackState, entries: Iterable<CatalogueEntry>, limit = 4): CatalogueEntry[] {
  const freqMhz = track.freqHz / 1e6;
  const scored: { entry: CatalogueEntry; score: number }[] = [];
  for (const raw of entries) {
    const entry = raw as CatalogueShape;
    const inBand = (entry.bandes ?? []).some((band) => present(band.basMHz) && present(band.hautMHz) && freqMhz >= band.basMHz - 5 && freqMhz <= band.hautMHz + 5);
    const sameSignature = entry.signature === track.signature && track.signature !== "unknown";
    const sameVendor = Boolean(track.vendor && entry.constructeur && entry.constructeur.toLowerCase().includes(track.vendor.toLowerCase()));
    const score = (sameSignature ? 2 : 0) + (inBand ? 1 : 0) + (sameVendor ? 2 : 0);
    if (sameSignature || sameVendor) scored.push({ entry, score });
  }
  return scored.sort((a, b) => b.score - a.score).slice(0, limit).map((item) => item.entry);
}
