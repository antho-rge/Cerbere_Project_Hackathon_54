import { expect, test } from "bun:test";
import { hasEnoughObservations } from "../../src/server/fusion/likelihood.ts";
import { credibleRings } from "../../src/server/fusion/credibleRegions.ts";
import { gaussianPrior } from "../../src/server/fusion/posterior.ts";
import { DisplacementWindow } from "../../src/server/tracking/displacement.ts";
import { extendTrail } from "../../src/server/tracking/trackTrail.ts";
import { distanceM } from "../../src/shared/geo.ts";
import type { DetectionMessage, RemoteIdMessage, TrackState } from "../../src/shared/protocol.ts";
import { makeHarness, offset, type Harness } from "./harness.ts";

const EXTERNAL = { kind: "sdr" as const, agentClass: "sdr-wide" as const, caps: { sdr: "externe", iq: false, external: true, fMinHz: 70e6, fMaxHz: 6e9 } };
const TARGET = offset(120, 260);
const WEST = offset(-300, 0);
const EAST = offset(300, 0);

function rangeTo(station: { lat: number; lon: number }, altM = 40): number {
  return Math.hypot(distanceM(station.lat, station.lon, TARGET.lat, TARGET.lon), altM - 1.5);
}

function detection(harness: Harness, nodeId: string, rangeM: number | undefined): DetectionMessage {
  return {
    type: "detection",
    nodeId,
    t: harness.now(),
    freqHz: 5_800_000_000,
    bwHz: 1e7,
    rssiDb: -70,
    snrDb: 18,
    signature: "dji",
    confidence: 0.7,
    source: "sdr",
    ...(rangeM === undefined ? {} : { rangeM, rangeSigmaM: rangeM * 0.15, rangeSource: "radar" as const }),
  };
}

function bandTrack(harness: Harness): TrackState {
  return harness.engine.state().tracks.find((track) => track.trackId.startsWith("k-"))!;
}

test("un anneau seul reste un anneau : pas de point inventé", () => {
  expect(hasEnoughObservations([], [], null, 1)).toBe(false);
  expect(hasEnoughObservations([], [], null, 2)).toBe(true);
  expect(hasEnoughObservations([], [{ x: 0, y: 0, azimuthDeg: 10, sigmaDeg: 10 }], null, 1)).toBe(true);
  const harness = makeHarness();
  const west = harness.join("n-ouest", { name: "Ouest", ...EXTERNAL }, WEST);
  for (let second = 0; second < 5; second += 1) {
    west.send(detection(harness, "n-ouest", rangeTo(WEST)));
    harness.advance(1_000);
  }
  expect(bandTrack(harness).estimate).toBeNull();
});

test("deux anneaux et un relèvement donnent un point près de la cible", () => {
  const harness = makeHarness();
  const west = harness.join("n-ouest", { name: "Ouest", ...EXTERNAL }, WEST);
  const east = harness.join("n-est", { name: "Est", ...EXTERNAL }, EAST);
  for (let second = 0; second < 8; second += 1) {
    west.send(detection(harness, "n-ouest", rangeTo(WEST)));
    east.send(detection(harness, "n-est", rangeTo(EAST)));
    west.send({ type: "bearing", nodeId: "n-ouest", t: harness.now(), freqHz: 5.8e9, azimuthDeg: 55, sigmaDeg: 10, method: "sweep" });
    harness.advance(1_000);
  }
  const estimate = bandTrack(harness).estimate!;
  expect(estimate.inputs!.ranges).toBe(2);
  expect(distanceM(estimate.lat, estimate.lon, TARGET.lat, TARGET.lon)).toBeLessThan(60);
  expect(estimate.regions!.p90.length).toBeGreaterThan(0);
});

function remoteId(harness: Harness, position: { lat: number; lon: number }, uasId = "1581F5FJD239C00DW22E"): RemoteIdMessage {
  return {
    type: "remoteid",
    nodeId: "phone",
    t: harness.now(),
    transport: "ble4",
    rssiDb: -70,
    mac: "60:60:1f:aa:bb:01",
    uasId,
    drone: { lat: position.lat, lon: position.lon, heightM: 40, speedMs: 6, trackDeg: 90 },
  };
}

test("piste radio rapprochée d'un drone annoncé : même bande, même instant, anneau compatible", () => {
  const harness = makeHarness();
  const west = harness.join("n-ouest", { name: "Ouest", ...EXTERNAL }, WEST);
  const phone = harness.join("phone", { name: "Téléphone", kind: "phone", agentClass: "phone-wifi" }, offset(0, -200));
  for (let second = 0; second < 6; second += 1) {
    west.send(detection(harness, "n-ouest", rangeTo(WEST)));
    phone.send(remoteId(harness, TARGET));
    harness.advance(1_000);
  }
  const track = bandTrack(harness);
  expect(track.positionSource).toBe("annoncée");
  expect(track.announcedUasId).toBe("1581F5FJD239C00DW22E");
  expect(track.vendor).toBe("DJI");
  expect(track.estimate!.lat).toBeCloseTo(TARGET.lat, 6);
  expect(track.speedMs).toBe(6);
  expect(track.courseDeg).toBe(90);
  const links = harness.engine.journal.query({ since: null, levels: [], kinds: ["remoteid-linked"], words: [], limit: 10 });
  expect(links.total).toBe(1);
  expect(links.entries[0]!.trackId).toBe(track.trackId);
});

test("une annonce hors de l'anneau ne rapproche pas la piste, une annonce suspecte non plus", () => {
  const harness = makeHarness();
  const west = harness.join("n-ouest", { name: "Ouest", ...EXTERNAL }, WEST);
  const phone = harness.join("phone", { name: "Téléphone", kind: "phone", agentClass: "phone-wifi" }, offset(0, -200));
  for (let second = 0; second < 6; second += 1) {
    west.send(detection(harness, "n-ouest", rangeTo(WEST)));
    phone.send(remoteId(harness, offset(-300, 30)));
    harness.advance(1_000);
  }
  const track = bandTrack(harness);
  expect(track.positionSource).toBe("mesurée");
  expect(track.estimate).toBeNull();
});

test("trace espacée et bornée, vitesse seulement quand le déplacement dépasse l'incertitude", () => {
  const trail: [number, number][] = [];
  expect(extendTrail(trail, 48.7, 6.2)).toBe(true);
  expect(extendTrail(trail, 48.70001, 6.2)).toBe(false);
  for (let index = 1; index <= 200; index += 1) extendTrail(trail, 48.7 + index * 0.0001, 6.2);
  expect(trail).toHaveLength(150);
  const window = new DisplacementWindow();
  for (let second = 0; second <= 20; second += 1) window.add(second * 1_000, second * 6, 0);
  expect(window.measure(40)).toEqual({ speedMs: 6, courseDeg: 90 });
  expect(window.measure(200)).toEqual({ speedMs: null, courseDeg: null });
  const still = new DisplacementWindow();
  for (let second = 0; second <= 20; second += 1) still.add(second * 1_000, (second % 2) * 15, 0);
  expect(still.measure(20).speedMs).toBeNull();
});

test("traces et lastSeenT remplis pour les pistes localisées du simulateur", () => {
  const harness = makeHarness(3);
  harness.engine.control({ action: "loadScenario", scenarioId: "traversee" });
  harness.advance(40_000);
  const track = harness.engine.state().tracks.find((candidate) => candidate.estimate !== null)!;
  expect(track.trail!.length).toBeGreaterThan(3);
  for (let index = 1; index < track.trail!.length; index += 1) {
    const [lonA, latA] = track.trail![index - 1]!;
    const [lonB, latB] = track.trail![index]!;
    expect(distanceM(latA, lonA, latB, lonB)).toBeGreaterThanOrEqual(4.99);
  }
  expect(track.lastSeenT).toBeGreaterThan(harness.now() - 5_000);
  expect(track.captureCount).toBe(0);
});

test("régions de confiance : la zone à 90 % entoure la zone à 50 % et le pic", () => {
  const grid = { originX: -500, originY: -500, cellM: 10, cols: 100, rows: 100 };
  const values = gaussianPrior(grid, 100, -50, 60);
  const p50 = credibleRings(grid, values, 0.5);
  const p90 = credibleRings(grid, values, 0.9);
  expect(p50).toHaveLength(1);
  expect(p90).toHaveLength(1);
  const radius = (ring: { x: number; y: number }[]) => Math.max(...ring.map((point) => Math.hypot(point.x - 100, point.y + 50)));
  expect(radius(p50[0]!)).toBeGreaterThan(60);
  expect(radius(p50[0]!)).toBeLessThan(85);
  expect(radius(p90[0]!)).toBeGreaterThan(radius(p50[0]!));
  expect(radius(p90[0]!)).toBeLessThan(150);
});
