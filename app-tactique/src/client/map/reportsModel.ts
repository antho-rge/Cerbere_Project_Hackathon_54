import type { Feature } from "geojson";
import { formatMhz } from "../../shared/bands.ts";
import { isDirective } from "../../shared/antenna.ts";
import { destination } from "../../shared/geo.ts";
import type { NodeState, StationReport, TrackState } from "../../shared/protocol.ts";
import { formatAge, SIGNATURE_LABELS } from "../ui/format.ts";
import { antennaAim, ridingHostOf } from "./antennaAim.ts";
import { annulusPolygon, arcLine, feature, wedgePolygon } from "./geometry.ts";

const OMNI_LABEL_BEARING_DEG = 45;
const LABEL_BEARING_STEP_DEG = 25;

export type RangeBand = { rangeM: number; innerM: number; outerM: number; hasSpread: boolean };
export type Sector = { azimuthDeg: number; halfWidthDeg: number };
export type ReportPlacement = { report: StationReport; station: NodeState; lat: number; lon: number; sector: Sector | null };
export type ReportLabel = { id: string; trackId: string; lat: number; lon: number; text: string; hasRange: boolean; isInView: boolean };

export function rangeBandOf(report: StationReport): RangeBand | null {
  const rangeM = report.rangeM;
  if (rangeM === null || !Number.isFinite(rangeM) || rangeM <= 0) return null;
  const sigmaM = report.rangeSigmaM !== null && Number.isFinite(report.rangeSigmaM) && report.rangeSigmaM > 0 ? report.rangeSigmaM : 0;
  return { rangeM, innerM: Math.max(0, rangeM - sigmaM), outerM: rangeM + sigmaM, hasSpread: sigmaM > 0 };
}

export function sectorOf(station: NodeState, everyone: readonly NodeState[]): Sector | null {
  const host = ridingHostOf(station, everyone) ?? station;
  const { antenna, azimuthDeg } = antennaAim(host, station);
  if (!isDirective(antenna) || azimuthDeg === null || antenna.beamwidthDeg >= 360) return null;
  return { azimuthDeg, halfWidthDeg: antenna.beamwidthDeg / 2 };
}

export function placeReports(track: TrackState, everyone: readonly NodeState[]): ReportPlacement[] {
  return (track.reports ?? []).flatMap((report) => {
    const station = everyone.find((node) => node.nodeId === report.nodeId);
    if (!station) return [];
    const host = ridingHostOf(station, everyone);
    const lat = station.lat ?? host?.lat ?? null;
    const lon = station.lon ?? host?.lon ?? null;
    if (lat === null || lon === null) return [];
    return [{ report, station, lat, lon, sector: sectorOf(station, everyone) }];
  });
}

export function rangeFeatures(placement: ReportPlacement, props: { trackId: string; isInView: boolean }): Feature[] {
  const band = rangeBandOf(placement.report);
  const { lat, lon, sector } = placement;
  if (!band) return [feature({ type: "Point", coordinates: [lon, lat] }, { role: "ecoute", ...props })];
  const features: Feature[] = [];
  if (band.hasSpread) {
    const area = sector
      ? wedgePolygon(lat, lon, sector.azimuthDeg, sector.halfWidthDeg, band.outerM, band.innerM)
      : annulusPolygon(lat, lon, band.innerM, band.outerM);
    features.push(feature(area, { role: "anneau", ...props }));
    for (const edgeM of [band.innerM, band.outerM].filter((radius) => radius > 0)) {
      features.push(feature(arcLine(lat, lon, edgeM, sector?.azimuthDeg ?? 0, sector?.halfWidthDeg ?? 180), { role: "anneau-bord", ...props }));
    }
  }
  features.push(feature(arcLine(lat, lon, band.rangeM, sector?.azimuthDeg ?? 0, sector?.halfWidthDeg ?? 180), { role: "distance", ...props }));
  return features;
}

export function labelFor(placement: ReportPlacement, trackId: string, slot: number, isInView: boolean): ReportLabel {
  const band = rangeBandOf(placement.report);
  const id = `${trackId}:${placement.report.nodeId}`;
  if (!band) return { id, trackId, lat: placement.lat, lon: placement.lon, text: `${trackId} · entendue`, hasRange: false, isInView };
  const bearing = (placement.sector?.azimuthDeg ?? OMNI_LABEL_BEARING_DEG) + slot * LABEL_BEARING_STEP_DEG;
  const point = destination(placement.lat, placement.lon, bearing, band.rangeM);
  return { id, trackId, lat: point.lat, lon: point.lon, text: `${trackId} · ${rangeText(placement.report)}`, hasRange: true, isInView };
}

export function formatRangeM(meters: number): string {
  if (meters >= 10_000) return `${Math.round(meters / 1000)} km`;
  if (meters >= 1000) return `${(meters / 1000).toFixed(1).replace(".", ",")} km`;
  return `${Math.round(meters)} m`;
}

export function rangeText(report: StationReport): string {
  const band = rangeBandOf(report);
  if (!band) return "";
  const spread = band.hasSpread ? ` ± ${formatRangeM(report.rangeSigmaM!)}` : "";
  return `≈ ${formatRangeM(band.rangeM)}${spread}`;
}

export function stationNames(reports: readonly StationReport[], nameOf: (nodeId: string) => string): string {
  const names = reports.map((report) => nameOf(report.nodeId));
  if (names.length <= 1) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} et ${names.at(-1)}`;
}

export function missingPositionText(track: TrackState, nameOf: (nodeId: string) => string): string | null {
  if (track.estimate) return null;
  const reports = track.reports ?? [];
  if (reports.length === 0) return "pas encore de position";
  if (reports.length === 1) {
    const report = reports[0]!;
    const range = rangeText(report);
    return `entendue par ${nameOf(report.nodeId)} seul : pas de position${range ? `, distance ${range}` : ""}`;
  }
  return `entendue par ${stationNames(reports, nameOf)} : pas encore de position`;
}

export function reportFields(report: StationReport): string[] {
  return [
    formatMhz(report.freqHz),
    `largeur ${formatBandwidth(report.bwHz)}`,
    `niveau ${formatSigned(report.rssiDb)} dB`,
    `dépassement ${formatSigned(report.snrDb)} dB`,
    `${SIGNATURE_LABELS[report.signature]} ${Math.round(report.confidence * 100)} %`,
    report.rangeM !== null ? `distance ${rangeText(report)}` : "sans distance",
    formatAge(report.ageMs),
  ];
}

export function reportExtras(report: StationReport): string[] {
  return [report.hint, report.isExternal ? "relayé d'un logiciel externe" : null].filter((text): text is string => Boolean(text));
}

export function reportsBounds(track: TrackState, everyone: readonly NodeState[]): [[number, number], [number, number]] | null {
  const placements = placeReports(track, everyone);
  if (placements.length === 0) return null;
  const corners = placements.flatMap((placement) => {
    const reach = rangeBandOf(placement.report)?.outerM ?? 0;
    if (reach === 0) return [[placement.lon, placement.lat] as [number, number]];
    return [0, 90, 180, 270].map((bearing) => {
      const point = destination(placement.lat, placement.lon, bearing, reach);
      return [point.lon, point.lat] as [number, number];
    });
  });
  const lons = corners.map((corner) => corner[0]);
  const lats = corners.map((corner) => corner[1]);
  return [
    [Math.min(...lons), Math.min(...lats)],
    [Math.max(...lons), Math.max(...lats)],
  ];
}

function formatBandwidth(hz: number): string {
  if (!Number.isFinite(hz) || hz <= 0) return "--";
  if (hz >= 1e6) return `${(hz / 1e6).toFixed(hz % 1e6 === 0 ? 0 : 1).replace(".", ",")} MHz`;
  return `${Math.round(hz / 1e3)} kHz`;
}

function formatSigned(value: number): string {
  if (!Number.isFinite(value)) return "--";
  const rounded = Math.round(value);
  return rounded > 0 ? `+${rounded}` : rounded < 0 ? `−${Math.abs(rounded)}` : "0";
}
