import { expect, test } from "bun:test";
import { destination, distanceM } from "../../src/shared/geo.ts";
import type { DetectionMessage } from "../../src/shared/protocol.ts";
import { WIFI_CAPS, makeHarness, modelRssi, offset, type FakeNode } from "./harness.ts";

const PHONE_SPOTS: [number, number][] = [
  [-280, -230],
  [300, -250],
  [290, 280],
  [-260, 270],
  [10, -30],
];

function accessPoint(nodeId: string, t: number, mac: string, rssiDb: number, extra: Partial<DetectionMessage> = {}): DetectionMessage {
  return {
    type: "detection",
    nodeId,
    t,
    freqHz: 2_437_000_000,
    bwHz: 20_000_000,
    rssiDb,
    snrDb: rssiDb + 95,
    signature: "wifi",
    confidence: 0.9,
    source: "wifi-ap",
    mac,
    ssid: "ANAFI-123",
    vendor: "Parrot",
    model: "Anafi",
    ...extra,
  };
}

test("une detection avec mac ouvre une piste par adresse MAC, pas par bande et signature", () => {
  const harness = makeHarness();
  const node = harness.join("pc-1", { name: "PC", kind: "sdr", caps: WIFI_CAPS }, offset(0, 0));
  node.send(accessPoint("pc-1", harness.now(), "90:03:B7:11:22:33", -60));
  node.send(accessPoint("pc-1", harness.now(), "90:03:b7:44:55:66", -75, { model: null, ssid: "Bebop2-9" }));
  node.send(accessPoint("pc-1", harness.now(), "90:03:b7:11:22:33", -61));
  harness.advance(1_100);
  const tracks = harness.engine.state().tracks;
  expect(tracks.length).toBe(2);
  expect(tracks.every((track) => track.trackId.startsWith("m-") && track.source === "wifi-ap")).toBe(true);
  expect(tracks.map((track) => track.mac)).toEqual(["90:03:b7:11:22:33", "90:03:b7:44:55:66"]);
  expect(tracks.map((track) => track.label)).toEqual(["Anafi", "Bebop2-9"]);
  node.send({ ...accessPoint("pc-1", harness.now(), "", -60), mac: null, snrDb: 30 });
  harness.advance(300);
  expect(harness.engine.state().tracks.some((track) => track.trackId.startsWith("k-") && track.mac === undefined)).toBe(true);
});

test("le RSSI d'un message remoteid alimente la piste de ce drone", () => {
  const harness = makeHarness();
  const pc = harness.join("pc-1", { name: "PC", kind: "sdr", caps: WIFI_CAPS }, offset(0, 0));
  const phone = harness.join("tel-1", { name: "Tel", kind: "phone", caps: WIFI_CAPS }, offset(300, 0));
  pc.send({ ...accessPoint("pc-1", harness.now(), "60:60:1f:aa:bb:01", -70), source: "remoteid", uasId: "1581F", signature: "unknown" });
  phone.send({ type: "remoteid", nodeId: "tel-1", t: harness.now(), transport: "ble4", rssiDb: -80, mac: "60:60:1f:aa:bb:01", uasId: "1581F", drone: { lat: 48.7, lon: 6.2 } });
  harness.advance(1_100);
  const tracks = harness.engine.state().tracks;
  expect(tracks.length).toBe(1);
  expect(tracks[0]!.detectedBy!.sort()).toEqual(["pc-1", "tel-1"]);
  expect(tracks[0]!.uasId).toBe("1581F");
  expect(tracks[0]!.status).toBe("confirmed");
});

test("fusion Wi-Fi : mesures asynchrones et lentes, une estimation honnête quand même", () => {
  const harness = makeHarness();
  const truth = offset(60, 40);
  const nodes = PHONE_SPOTS.map(([east, north], index) => {
    const at = offset(east, north);
    return { node: harness.join(`tel-${index}`, { name: `Tel ${index}`, kind: "phone", caps: WIFI_CAPS }, at), at, nextAt: harness.now() + index * 1_700 };
  });
  for (let second = 0; second < 60; second += 1) {
    for (const entry of nodes) {
      if (harness.now() < entry.nextAt) continue;
      entry.node.send(accessPoint(entry.node.nodeId, harness.now(), "90:03:b7:11:22:33", modelRssi(entry.at, truth, 50)));
      entry.nextAt = harness.now() + 3_000 + ((second * 7919 + entry.node.nodeId.length * 131) % 27_000);
    }
    harness.advance(1_000);
  }
  const track = harness.engine.state().tracks[0]!;
  expect(track.estimate).not.toBeNull();
  const errorM = distanceM(track.estimate!.lat, track.estimate!.lon, truth.lat, truth.lon);
  expect(errorM).toBeLessThan(track.estimate!.cep90M);
  expect(errorM).toBeLessThan(200);
});

function spoofHarness(announcedShiftM: number) {
  const harness = makeHarness();
  const truth = offset(40, -60);
  const nodes: { node: FakeNode; at: { lat: number; lon: number } }[] = PHONE_SPOTS.map(([east, north], index) => {
    const at = offset(east, north);
    return { node: harness.join(`tel-${index}`, { name: `Tel ${index}`, kind: "phone", caps: WIFI_CAPS }, at), at };
  });
  const announced = destination(truth.lat, truth.lon, 45, announcedShiftM);
  const suspectAt: number[] = [];
  for (let second = 0; second < 30; second += 1) {
    for (const { node, at } of nodes) {
      node.send({
        type: "remoteid",
        nodeId: node.nodeId,
        t: harness.now(),
        transport: "ble4",
        rssiDb: modelRssi(at, truth),
        mac: "de:ad:be:ef:00:01",
        uasId: "FAKE01",
        drone: { lat: announced.lat, lon: announced.lon, heightM: 40 },
      });
    }
    harness.advance(1_000);
    if (harness.engine.state().announced![0]!.isSuspect) suspectAt.push(second);
  }
  return { harness, drone: harness.engine.state().announced![0]! , suspectAt };
}

test("écart annoncé / mesuré : suspect au-delà de la zone à 95 % pendant plus de 5 s, alerte au journal", () => {
  const { harness, drone, suspectAt } = spoofHarness(600);
  expect(drone.trackId).toMatch(/^m-/);
  expect(drone.gapM).toBeGreaterThan(400);
  expect(drone.isSuspect).toBe(true);
  expect(suspectAt[0]).toBeGreaterThanOrEqual(5);
  const alerts = harness.engine.events.recent().filter((entry) => entry.level === "alert" && entry.text.includes("FAKE01 SUSPECT"));
  expect(alerts.length).toBe(1);
});

test("drone honnête : écart faible, jamais suspect", () => {
  const { drone, suspectAt } = spoofHarness(0);
  expect(drone.gapM).toBeLessThan(150);
  expect(drone.isSuspect).toBe(false);
  expect(suspectAt.length).toBe(0);
});
