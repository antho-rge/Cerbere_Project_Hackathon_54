import { describe, expect, test } from "bun:test";
import type { LineString, Polygon } from "geojson";
import { YAGI_ANTENNA } from "../../src/shared/antenna.ts";
import { bearingDeg, distanceM, signedAngleDiffDeg } from "../../src/shared/geo.ts";
import type { NodeState, StationReport, TrackState } from "../../src/shared/protocol.ts";
import { annulusPolygon, arcLine } from "../../src/client/map/geometry.ts";
import {
  labelFor,
  missingPositionText,
  placeReports,
  rangeBandOf,
  rangeFeatures,
  rangeText,
  reportExtras,
  reportFields,
  reportsBounds,
  sectorOf,
} from "../../src/client/map/reportsModel.ts";

const STATION = { lat: 48.81019, lon: 7.83826 };

function report(patch: Partial<StationReport> = {}): StationReport {
  return {
    nodeId: "n-pc-toit",
    freqHz: 5_799_846_102,
    bwHz: 10_000_000,
    rssiDb: -72.1,
    snrDb: 15.2,
    signature: "dji",
    confidence: 0.7,
    hint: "vidéo DJI (forme du spectre) · ≈ 154 m ± 100 m",
    rangeM: 153.5,
    rangeSigmaM: 99.8,
    isExternal: true,
    ageMs: 420,
    ...patch,
  };
}

function node(patch: Partial<NodeState> = {}): NodeState {
  return { nodeId: "n-pc-toit", name: "PC toit", kind: "sdr", lat: STATION.lat, lon: STATION.lon, altM: null, headingDeg: null, pitchDeg: null, lastSeenMs: 200, rssiDb: null, mode: "scan", clockOffsetMs: null, ...patch };
}

function track(patch: Partial<TrackState> = {}): TrackState {
  return { trackId: "k-1", freqHz: 5_799_846_102, signature: "dji", confirmedBy: [], estimate: null, heatmap: null, status: "candidate", reports: [report()], ...patch };
}

const radiusOf = ([lon, lat]: number[]) => distanceM(STATION.lat, STATION.lon, lat!, lon!);

describe("anneau de distance", () => {
  test("bornes de l'anneau : rangeM ± rangeSigmaM, jamais sous zéro", () => {
    expect(rangeBandOf(report())).toEqual({ rangeM: 153.5, innerM: 53.7, outerM: 253.3, hasSpread: true });
    expect(rangeBandOf(report({ rangeM: 40, rangeSigmaM: 100 }))).toMatchObject({ innerM: 0, outerM: 140 });
    expect(rangeBandOf(report({ rangeSigmaM: null }))).toEqual({ rangeM: 153.5, innerM: 153.5, outerM: 153.5, hasSpread: false });
    expect(rangeBandOf(report({ rangeM: null, rangeSigmaM: null }))).toBeNull();
  });

  test("anneau complet : un trou intérieur et un bord extérieur aux bons rayons", () => {
    const polygon = annulusPolygon(STATION.lat, STATION.lon, 53.7, 253.3);
    expect(polygon.coordinates).toHaveLength(2);
    for (const point of polygon.coordinates[0]!) expect(radiusOf(point)).toBeCloseTo(253.3, 0);
    for (const point of polygon.coordinates[1]!) expect(radiusOf(point)).toBeCloseTo(53.7, 0);
    expect(annulusPolygon(STATION.lat, STATION.lon, 0, 100).coordinates).toHaveLength(1);
  });

  test("arc limité au secteur, cercle fermé sinon", () => {
    const arc = arcLine(STATION.lat, STATION.lon, 150, 90, 30);
    const azimuths = arc.coordinates.map(([lon, lat]) => bearingDeg(STATION.lat, STATION.lon, lat!, lon!));
    for (const azimuth of azimuths) expect(Math.abs(signedAngleDiffDeg(azimuth, 90))).toBeLessThanOrEqual(30.01);
    expect(azimuths[0]).toBeCloseTo(60, 0);
    expect(azimuths.at(-1)).toBeCloseTo(120, 0);
    const circle = arcLine(STATION.lat, STATION.lon, 150, 0, 180);
    expect(circle.coordinates[0]).toEqual(circle.coordinates.at(-1)!);
  });

  test("poste omni : anneau, deux bords pointillés et un trait à la distance", () => {
    const [placement] = placeReports(track(), [node()]);
    expect(placement!.sector).toBeNull();
    const features = rangeFeatures(placement!, { trackId: "k-1", isInView: true });
    expect(features.map((item) => item.properties!.role)).toEqual(["anneau", "anneau-bord", "anneau-bord", "distance"]);
    const line = features.at(-1)!.geometry as LineString;
    for (const point of line.coordinates) expect(radiusOf(point)).toBeCloseTo(153.5, 0);
  });

  test("antenne directive pointée : l'anneau se limite au lobe autour de la visée", () => {
    const station = node({ caps: { antenna: YAGI_ANTENNA }, aimAzimuthDeg: 200 });
    expect(sectorOf(station, [station])).toEqual({ azimuthDeg: 200, halfWidthDeg: 30 });
    const [placement] = placeReports(track(), [station]);
    const area = rangeFeatures(placement!, { trackId: "k-1", isInView: false })[0]!.geometry as Polygon;
    for (const point of area.coordinates[0]!) {
      const radius = radiusOf(point);
      expect(radius).toBeGreaterThan(53);
      expect(radius).toBeLessThan(254);
      expect(Math.abs(signedAngleDiffDeg(bearingDeg(STATION.lat, STATION.lon, point[1]!, point[0]!), 200))).toBeLessThanOrEqual(30.01);
    }
    const label = labelFor(placement!, "k-1", 0, false);
    expect(bearingDeg(STATION.lat, STATION.lon, label.lat, label.lon)).toBeCloseTo(200, 0);
  });

  test("antenne directive sans visée connue : cercle complet", () => {
    const station = node({ caps: { antenna: YAGI_ANTENNA } });
    expect(sectorOf(station, [station])).toBeNull();
  });

  test("sans distance : un seul signe d'écoute au poste", () => {
    const [placement] = placeReports(track({ reports: [report({ rangeM: null, rangeSigmaM: null })] }), [node()]);
    const features = rangeFeatures(placement!, { trackId: "k-1", isInView: false });
    expect(features).toHaveLength(1);
    expect(features[0]!.properties!.role).toBe("ecoute");
    expect(labelFor(placement!, "k-1", 0, false).text).toBe("k-1 · entendue");
  });

  test("sans distance d'écart : seulement le trait", () => {
    const [placement] = placeReports(track({ reports: [report({ rangeSigmaM: null })] }), [node()]);
    expect(rangeFeatures(placement!, { trackId: "k-1", isInView: false }).map((item) => item.properties!.role)).toEqual(["distance"]);
  });

  test("poste sans position : rien n'est tracé", () => {
    expect(placeReports(track(), [node({ lat: null, lon: null })])).toHaveLength(0);
    expect(placeReports(track(), [])).toHaveLength(0);
  });

  test("étiquette : identifiant de piste et distance", () => {
    const [placement] = placeReports(track(), [node()]);
    expect(labelFor(placement!, "k-1", 0, true).text).toBe("k-1 · ≈ 154 m ± 100 m");
  });

  test("cadrage : la boîte contient l'anneau extérieur", () => {
    const bounds = reportsBounds(track(), [node()])!;
    const [[west, south], [east, north]] = bounds;
    expect(distanceM(STATION.lat, STATION.lon, north, STATION.lon)).toBeCloseTo(253.3, 0);
    expect(distanceM(STATION.lat, west, STATION.lat, east)).toBeCloseTo(506.6, 0);
    expect(south).toBeLessThan(STATION.lat);
    expect(reportsBounds(track({ reports: [] }), [node()])).toBeNull();
  });
});

describe("texte de la liste des pistes", () => {
  const nameOf = (nodeId: string) => ({ "n-pc-toit": "PC toit", "n-b": "Bravo" })[nodeId] ?? nodeId;

  test("piste sans position entendue par un seul poste", () => {
    expect(missingPositionText(track(), nameOf)).toBe("entendue par PC toit seul : pas de position, distance ≈ 154 m ± 100 m");
    expect(missingPositionText(track({ reports: [report({ rangeM: null, rangeSigmaM: null })] }), nameOf)).toBe("entendue par PC toit seul : pas de position");
  });

  test("plusieurs postes, aucun relevé, ou position connue", () => {
    expect(missingPositionText(track({ reports: [report(), report({ nodeId: "n-b" })] }), nameOf)).toBe("entendue par PC toit et Bravo : pas encore de position");
    expect(missingPositionText(track({ reports: [] }), nameOf)).toBe("pas encore de position");
    expect(missingPositionText(track({ estimate: { lat: 1, lon: 2, cep50M: 30, cep90M: 80 } }), nameOf)).toBeNull();
  });

  test("ligne de relevé détaillée", () => {
    expect(reportFields(report())).toEqual(["5,800 GHz", "largeur 10 MHz", "niveau −72 dB", "dépassement +15 dB", "DJI 70 %", "distance ≈ 154 m ± 100 m", "à l'instant"]);
    expect(reportFields(report({ rangeM: null, rangeSigmaM: null, ageMs: 5_200 })).slice(-2)).toEqual(["sans distance", "il y a 5 s"]);
    expect(reportExtras(report())).toEqual(["vidéo DJI (forme du spectre) · ≈ 154 m ± 100 m", "relayé d'un logiciel externe"]);
    expect(reportExtras(report({ hint: null, isExternal: false }))).toEqual([]);
    expect(rangeText(report({ rangeM: 1530, rangeSigmaM: 250 }))).toBe("≈ 1,5 km ± 250 m");
  });
});
