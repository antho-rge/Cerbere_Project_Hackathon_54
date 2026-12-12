import { expect, test } from "bun:test";
import { DEFAULT_FUSION_PARAMS, TrackFusion, type GeoBearingObservation, type GeoRssObservation } from "../../src/server/fusion/trackFusion.ts";
import { bearingLogLikelihoodAt, computeLogLikelihood, logMeanExp } from "../../src/server/fusion/likelihood.ts";
import { gaussian, seededRng } from "../../src/server/sim/random.ts";
import { bearingDeg, destination, distanceM } from "../../src/shared/geo.ts";

const CENTER = { lat: 48.7152, lon: 6.2046 };
const SPREAD_NODES: [number, number][] = [
  [-260, -210],
  [270, -230],
  [290, 240],
  [-240, 260],
  [40, 30],
];

function offset(eastM: number, northM: number) {
  const east = destination(CENTER.lat, CENTER.lon, 90, eastM);
  return destination(east.lat, east.lon, 0, northM);
}

function rssObservations(target: { lat: number; lon: number }, altM: number, sigmaDb: number, seed: number, nodes = SPREAD_NODES): GeoRssObservation[] {
  const rng = seededRng(seed);
  return nodes.map(([east, north], index) => {
    const position = offset(east, north);
    const distance = Math.hypot(distanceM(position.lat, position.lon, target.lat, target.lon), altM - 1.5);
    return {
      nodeId: `n-${index}`,
      lat: position.lat,
      lon: position.lon,
      altM: 1.5,
      rssDb: -20 - 25 * Math.log10(distance) + gaussian(rng) * sigmaDb,
      isDetected: true,
      headingDeg: null,
      antenna: null,
    };
  });
}

function runFusion(steps: (index: number) => { rss: GeoRssObservation[]; bearings: GeoBearingObservation[] }, count: number) {
  const fusion = new TrackFusion();
  let output = fusion.output();
  for (let index = 0; index < count; index += 1) {
    const { rss, bearings } = steps(index);
    output = fusion.step(index * 1000, rss, bearings, DEFAULT_FUSION_PARAMS);
  }
  return output;
}

test("RSS sans bruit : le pic tombe sur l'émetteur et le point affiché à moins de 60 m", () => {
  const target = offset(-160, -70);
  const output = runFusion(() => ({ rss: rssObservations(target, 1.5, 0, 1), bearings: [] }), 20);
  const error = distanceM(output.estimate!.lat, output.estimate!.lon, target.lat, target.lon);
  const peakError = distanceM(output.estimate!.peakLat!, output.estimate!.peakLon!, target.lat, target.lon);
  expect(peakError).toBeLessThan(15);
  expect(error).toBeLessThan(60);
});

test("RSS bruité (ombrage 4 dB) : erreur médiane sous 150 m et vérité dans le CEP90 la plupart du temps", () => {
  const errors: number[] = [];
  let inside = 0;
  for (let trial = 0; trial < 12; trial += 1) {
    const rng = seededRng(100 + trial);
    const target = offset((rng() - 0.5) * 500, (rng() - 0.5) * 500);
    const output = runFusion((step) => ({ rss: rssObservations(target, 60, 4, trial * 1000 + step), bearings: [] }), 20);
    const error = distanceM(output.estimate!.lat, output.estimate!.lon, target.lat, target.lon);
    errors.push(error);
    if (error <= output.estimate!.cep90M) inside += 1;
  }
  errors.sort((a, b) => a - b);
  expect(errors[Math.floor(errors.length / 2)]!).toBeLessThan(150);
  expect(inside / errors.length).toBeGreaterThanOrEqual(0.75);
});

test("trois relèvements à 8° : erreur sous 60 m", () => {
  const target = offset(120, 90);
  const stations = [offset(-300, -200), offset(300, -250), offset(-250, 300)];
  const rng = seededRng(5);
  const output = runFusion(
    () => ({
      rss: [],
      bearings: stations.map((station) => ({
        lat: station.lat,
        lon: station.lon,
        azimuthDeg: bearingDeg(station.lat, station.lon, target.lat, target.lon) + gaussian(rng) * 3,
        sigmaDeg: 8,
      })),
    }),
    10,
  );
  const error = distanceM(output.estimate!.lat, output.estimate!.lon, target.lat, target.lon);
  expect(error).toBeLessThan(60);
});

test("un relèvement faux ne tue pas l'estimation (mélange robuste)", () => {
  const value = bearingLogLikelihoodAt(0, 100, { x: 0, y: 0, azimuthDeg: 180, sigmaDeg: 8 }, 8);
  expect(Number.isFinite(value)).toBe(true);
  expect(value).toBeGreaterThan(Math.log(0.1 / (2 * Math.PI)) - 1e-9);
});

test("moins de deux RSS détectés et aucun relèvement : pas d'estimation", () => {
  const target = offset(0, 0);
  const output = runFusion(() => ({ rss: rssObservations(target, 1.5, 0, 1).slice(0, 1), bearings: [] }), 3);
  expect(output.estimate).toBeNull();
});

test("nœuds sur un cercle : la vraisemblance RSS a un jumeau miroir (piège de terrain)", () => {
  const ring: [number, number][] = [0, 72, 144, 216, 288].map((angle) => [350 * Math.sin((angle * Math.PI) / 180), 350 * Math.cos((angle * Math.PI) / 180)]);
  const grid = { originX: -1200, originY: -1200, cellM: 20, cols: 120, rows: 120 };
  const target = { x: -150, y: -60 };
  const observations = ring.map(([x, y], index) => ({
    nodeId: `r-${index}`,
    x,
    y,
    altM: 1.5,
    rssDb: -20 - 25 * Math.log10(Math.hypot(x - target.x, y - target.y)),
    isDetected: true,
    headingDeg: null,
    antenna: null,
  }));
  const logLikelihood = computeLogLikelihood(grid, observations, [], { pathLossExponent: 2.5, shadowingSigmaDb: 6, assumedAltM: 1.5, bearingSigmaFloorDeg: 8 });
  const scale = 350 ** 2 / Math.hypot(target.x, target.y) ** 2;
  const mirror = { x: target.x * scale, y: target.y * scale };
  const at = (point: { x: number; y: number }) => logLikelihood[Math.floor((point.y - grid.originY) / grid.cellM) * grid.cols + Math.floor((point.x - grid.originX) / grid.cellM)]!;
  expect(at(mirror)).toBeGreaterThan(-0.5);
});

test("logMeanExp reste stable", () => {
  expect(logMeanExp([-1000, -1000])).toBeCloseTo(-1000, 6);
  expect(logMeanExp([0, Math.log(3)])).toBeCloseTo(Math.log(2), 6);
});
