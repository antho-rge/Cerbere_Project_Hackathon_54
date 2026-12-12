import { afterAll, expect, test } from "bun:test";
import { existsSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Engine } from "../../src/server/engine.ts";
import { Hub, type Client } from "../../src/server/hub.ts";
import type { Link } from "../../src/server/link.ts";
import { startServer, type RunningServer } from "../../src/server/server.ts";
import { CAPTURE_POINTS_FILE, FileCapturePointStore } from "../../src/server/stations/capturePointStore.ts";
import { ANTENNA_PRESETS, YAGI_ANTENNA } from "../../src/shared/antenna.ts";
import type { AntennaPreset, CapturePointInput, ServerMessage, StationInfo } from "../../src/shared/protocol.ts";
import { CENTER, makeHarness, offset, START, WIFI_CAPS } from "./harness.ts";

const SDR_CAPS = { sdr: "hackrf", fMinHz: 1e6, fMaxHz: 6e9, maxRateHz: 20e6, iq: true, antenna: { kind: "omni" as const, gainDbi: 2, beamwidthDeg: 360, frontBackDb: 0 } };
const ROOF = offset(120, 80);

function pointFor(targetNodeId: string, overrides: Partial<CapturePointInput> = {}): CapturePointInput {
  return {
    targetNodeId,
    name: "Toit nord",
    lat: ROOF.lat,
    lon: ROOF.lon,
    altM: 162,
    accM: 3.2,
    aimAzimuthDeg: null,
    antenna: { kind: "omni", gainDbi: 3, beamwidthDeg: 360, frontBackDb: 0 },
    antennaLabel: "MARS MA-WO-UWB (omni large bande)",
    ...overrides,
  };
}

function temporarySessions(prefix: string): string {
  return mkdtempSync(join(tmpdir(), prefix));
}

type FakeSocketClient = { client: Client; received: ServerMessage[] };

function connect(hub: Hub): FakeSocketClient {
  const received: ServerMessage[] = [];
  const client = hub.open({ send: (data) => received.push(JSON.parse(data) as ServerMessage), close: () => undefined });
  return { client, received };
}

function errorsOf(received: ServerMessage[]): string[] {
  return received.flatMap((message) => (message.type === "error" ? [message.reason] : []));
}

function capturePointsOf(received: ServerMessage[]) {
  return received.flatMap((message) => (message.type === "capturePoint" ? [message] : []));
}

test("un téléphone marque le point de capture d'un poste : position, marqueur et message au poste", () => {
  const hub = new Hub({ sessionsDir: temporarySessions("point-"), seed: 1 });
  hub.stop();
  const stationLink = linkCollecting();
  hub.live.receive(stationLink.link, { type: "hello", nodeId: "n-hk01", name: "HackRF toit", kind: "sdr", agentClass: "sdr-wide", caps: SDR_CAPS });
  const phone = connect(hub);
  hub.receive(phone.client, { type: "hello", nodeId: "t-4202", name: "Téléphone Léa", kind: "phone", agentClass: "phone-wifi", caps: WIFI_CAPS });
  hub.receive(phone.client, { type: "control", command: { action: "setCapturePoint", point: pointFor("n-hk01") } });
  expect(errorsOf(phone.received)).toEqual([]);
  const node = hub.live.state().nodes.find((item) => item.nodeId === "n-hk01")!;
  expect(node.lat).toBeCloseTo(ROOF.lat, 9);
  expect(node.lon).toBeCloseTo(ROOF.lon, 9);
  expect(node.altM).toBe(162);
  expect(node.accM).toBe(3.2);
  expect(node.capturePoint?.name).toBe("Toit nord");
  expect(node.capturePoint?.markedBy).toBe("t-4202");
  expect(typeof node.capturePoint?.markedT).toBe("number");
  const sent = capturePointsOf(stationLink.received);
  expect(sent).toHaveLength(1);
  expect(sent[0]!.point?.markedBy).toBe("t-4202");
});

test("refus : poste inconnu, coordonnées hors limites, nom vide", () => {
  const hub = new Hub({ sessionsDir: temporarySessions("refus-"), seed: 1 });
  hub.stop();
  const stationLink = linkCollecting();
  hub.live.receive(stationLink.link, { type: "hello", nodeId: "n-hk01", name: "HackRF", kind: "sdr", agentClass: "sdr-wide", caps: SDR_CAPS });
  const phone = connect(hub);
  hub.receive(phone.client, { type: "hello", nodeId: "t-1", name: "Tél", kind: "phone", agentClass: "phone-wifi", caps: WIFI_CAPS });
  const attempts: CapturePointInput[] = [
    pointFor("n-fantome"),
    pointFor("n-hk01", { lat: 91 }),
    pointFor("n-hk01", { lon: -181 }),
    pointFor("n-hk01", { name: "   " }),
    pointFor("n-hk01", { lat: Number.NaN }),
  ];
  for (const point of attempts) hub.receive(phone.client, { type: "control", command: { action: "setCapturePoint", point } });
  expect(errorsOf(phone.received)).toEqual([
    "point de capture refusé : poste inconnu (n-fantome)",
    "point de capture refusé : latitude hors limites",
    "point de capture refusé : longitude hors limites",
    "point de capture refusé : nom vide",
    "point de capture refusé : latitude hors limites",
  ]);
  expect(hub.live.state().nodes.find((node) => node.nodeId === "n-hk01")?.capturePoint).toBeUndefined();
  expect(capturePointsOf(stationLink.received)).toHaveLength(0);
});

test("effacement : le poste reçoit point null, et un second effacement est refusé", () => {
  const hub = new Hub({ sessionsDir: temporarySessions("efface-"), seed: 1 });
  hub.stop();
  const stationLink = linkCollecting();
  hub.live.receive(stationLink.link, { type: "hello", nodeId: "n-hk01", name: "HackRF", kind: "sdr", agentClass: "sdr-wide", caps: SDR_CAPS });
  const screen = connect(hub);
  hub.receive(screen.client, { type: "hello", nodeId: "ui-1", name: "Carte", kind: "ui" });
  hub.receive(screen.client, { type: "control", command: { action: "setCapturePoint", point: pointFor("n-hk01") } });
  hub.receive(screen.client, { type: "control", command: { action: "clearCapturePoint", targetNodeId: "n-hk01" } });
  hub.receive(screen.client, { type: "control", command: { action: "clearCapturePoint", targetNodeId: "n-hk01" } });
  expect(capturePointsOf(stationLink.received).map((message) => message.point === null)).toEqual([false, true]);
  expect(errorsOf(screen.received)).toEqual(["effacement refusé : aucun point de capture pour n-hk01"]);
  const node = hub.live.state().nodes.find((item) => item.nodeId === "n-hk01")!;
  expect(node.capturePoint).toBeUndefined();
  expect(node.lat).toBeNull();
});

test("les points survivent au redémarrage et un poste jamais revu peut recevoir un nouveau point", () => {
  const sessionsDir = temporarySessions("persiste-");
  const path = join(sessionsDir, CAPTURE_POINTS_FILE);
  const first = new Engine(() => START, 1, { capturePointStore: new FileCapturePointStore(path) });
  const link = linkCollecting();
  first.receive(link.link, { type: "hello", nodeId: "n-hk01", name: "HackRF toit", kind: "sdr", agentClass: "sdr-wide", caps: SDR_CAPS });
  expect(first.setCapturePoint(pointFor("n-hk01"), "t-1")).toEqual({ ok: true });
  expect(existsSync(path)).toBe(true);
  expect(JSON.parse(readFileSync(path, "utf8"))[0].station.name).toBe("HackRF toit");

  const second = new Engine(() => START + 60_000, 1, { capturePointStore: new FileCapturePointStore(path) });
  expect(second.stations()).toEqual([
    { nodeId: "n-hk01", name: "HackRF toit", agentClass: "sdr-wide", sdr: "hackrf", isOnline: false, capturePoint: expect.objectContaining({ name: "Toit nord", markedBy: "t-1" }) },
  ]);
  expect(second.setCapturePoint(pointFor("n-hk01", { name: "Toit sud" }), "t-2")).toEqual({ ok: true });
  expect(second.setCapturePoint(pointFor("n-jamais-vu"), "t-2")).toEqual({ ok: false, reason: "poste inconnu (n-jamais-vu)" });

  const third = new Engine(() => START + 120_000, 1, { capturePointStore: new FileCapturePointStore(path) });
  expect(third.stations()[0]!.capturePoint?.name).toBe("Toit sud");
});

test("renvoi du point au poste à chaque hello", () => {
  const harness = makeHarness();
  harness.engine.receive(linkCollecting().link, { type: "hello", nodeId: "n-hk01", name: "HackRF", kind: "sdr", agentClass: "sdr-wide", caps: SDR_CAPS });
  harness.engine.setCapturePoint(pointFor("n-hk01"), "t-1");
  const reconnected = harness.join("n-hk01", { name: "HackRF", kind: "sdr", agentClass: "sdr-wide", caps: SDR_CAPS });
  const sent = capturePointsOf(reconnected.received);
  expect(sent).toHaveLength(1);
  expect(sent[0]!.point?.name).toBe("Toit nord");
  const stranger = harness.join("n-autre", { name: "Autre", kind: "sdr", agentClass: "sdr-wide", caps: SDR_CAPS });
  expect(capturePointsOf(stranger.received)).toHaveLength(0);
});

test("priorité de position : point de capture avant la pose propre et celle du téléphone apparié ; cap du téléphone", () => {
  const harness = makeHarness();
  const phoneAt = offset(-300, -300);
  const phone = harness.join("t-9", { name: "Tél", kind: "phone", agentClass: "phone-wifi", caps: WIFI_CAPS });
  phone.send({ type: "pose", nodeId: "t-9", t: harness.now(), lat: phoneAt.lat, lon: phoneAt.lon, headingDeg: 40, aimAzimuthDeg: 45 });
  harness.join("n-hk01", { name: "HackRF", kind: "sdr", agentClass: "sdr-wide", pairedWith: "t-9", caps: SDR_CAPS }, offset(500, 500));
  const nodeBefore = harness.engine.state().nodes.find((node) => node.nodeId === "n-hk01")!;
  expect(nodeBefore.lat).toBeCloseTo(phoneAt.lat, 9);
  harness.engine.setCapturePoint(pointFor("n-hk01", { aimAzimuthDeg: 200 }), "t-9");
  const node = harness.engine.state().nodes.find((item) => item.nodeId === "n-hk01")!;
  expect(node.lat).toBeCloseTo(ROOF.lat, 9);
  expect(node.lon).toBeCloseTo(ROOF.lon, 9);
  expect(node.headingDeg).toBe(40);
  expect(node.aimAzimuthDeg).toBe(45);
});

test("sans téléphone apparié, le cap vient de aimAzimuthDeg du point", () => {
  const harness = makeHarness();
  harness.join("n-hk01", { name: "HackRF", kind: "sdr", agentClass: "sdr-wide", caps: SDR_CAPS });
  harness.engine.setCapturePoint(pointFor("n-hk01", { aimAzimuthDeg: 370, antenna: YAGI_ANTENNA }), "t-9");
  const node = harness.engine.state().nodes.find((item) => item.nodeId === "n-hk01")!;
  expect(node.aimAzimuthDeg).toBe(10);
  expect(node.headingDeg).toBe(10);
});

test("l'antenne du point remplace caps.antenna dans l'état et dans la fusion", () => {
  const harness = makeHarness();
  harness.join("n-hk01", { name: "HackRF", kind: "sdr", agentClass: "sdr-wide", caps: SDR_CAPS }, CENTER);
  const record = harness.engine.registry.get("n-hk01")!;
  expect(harness.engine.registry.effectiveAntenna(record)).toEqual(SDR_CAPS.antenna);
  harness.engine.setCapturePoint(pointFor("n-hk01", { antenna: YAGI_ANTENNA, aimAzimuthDeg: 90 }), "t-9");
  expect(harness.engine.registry.effectiveAntenna(record)).toEqual(YAGI_ANTENNA);
  const node = harness.engine.state().nodes.find((item) => item.nodeId === "n-hk01")!;
  expect(node.caps?.antenna).toEqual(YAGI_ANTENNA);
  expect(record.caps.antenna).toEqual(SDR_CAPS.antenna);
});

test("dans la fusion, l'antenne directive du point oriente l'estimation", () => {
  const eastward = estimateWithAim(90);
  const westward = estimateWithAim(270);
  expect(eastward).not.toBeNull();
  expect(westward).not.toBeNull();
  expect(eastward!.lon).toBeGreaterThan(ROOF.lon);
  expect(westward!.lon).toBeLessThan(ROOF.lon);
});

test("sans point de capture, un PC sans position ne localise rien", () => {
  expect(estimateWithAim(null)).toBeNull();
});

function estimateWithAim(aimAzimuthDeg: number | null): { lat: number; lon: number } | null {
  const harness = makeHarness();
  const pc = harness.join("pc-1", { name: "PC Alfa", kind: "sdr", agentClass: "pc-wifi", caps: WIFI_CAPS });
  if (aimAzimuthDeg !== null) harness.engine.setCapturePoint(pointFor("pc-1", { antenna: YAGI_ANTENNA, aimAzimuthDeg }), "t-1");
  for (let second = 0; second < 4; second += 1) {
    pc.send({ type: "detection", nodeId: "pc-1", t: harness.now(), freqHz: 2_437_000_000, bwHz: 20_000_000, rssiDb: -62, snrDb: 30, signature: "wifi", confidence: 0.9, source: "wifi-ap", mac: "90:03:b7:11:22:33", ssid: "ANAFI-1" });
    harness.advance(1_000);
  }
  const estimate = harness.engine.state().tracks.find((track) => track.mac === "90:03:b7:11:22:33")?.estimate;
  return estimate ? { lat: estimate.lat, lon: estimate.lon } : null;
}

test("un point sans antenne garde celle annoncée par le poste", () => {
  const harness = makeHarness();
  harness.join("n-hk01", { name: "HackRF", kind: "sdr", agentClass: "sdr-wide", caps: SDR_CAPS });
  harness.engine.setCapturePoint(pointFor("n-hk01", { antenna: null }), "t-9");
  const node = harness.engine.state().nodes.find((item) => item.nodeId === "n-hk01")!;
  expect(node.caps?.antenna).toEqual(SDR_CAPS.antenna);
});

const started: RunningServer[] = [];
afterAll(async () => {
  for (const running of started) await running.stop();
});

async function serve(token: string | null): Promise<{ address: string; sessionsDir: string }> {
  const sessionsDir = temporarySessions("routes-");
  const running = await startServer({ port: 0, hostname: "127.0.0.1", token, sessionsDir, cataloguePath: join(tmpdir(), "absent.json") });
  started.push(running);
  running.hub.live.receive(linkCollecting().link, { type: "hello", nodeId: "n-hk01", name: "HackRF toit", kind: "sdr", agentClass: "sdr-wide", caps: SDR_CAPS });
  running.hub.live.receive(linkCollecting().link, { type: "hello", nodeId: "t-1", name: "Tél", kind: "phone", agentClass: "phone-wifi", caps: WIFI_CAPS });
  running.hub.live.setCapturePoint(pointFor("n-hk01"), "t-1");
  return { address: `127.0.0.1:${running.server.port}`, sessionsDir };
}

test("GET /api/stations et /api/antennes demandent le jeton", async () => {
  const { address, sessionsDir } = await serve("jeton-poste");
  expect((await fetch(`http://${address}/api/stations`)).status).toBe(401);
  expect((await fetch(`http://${address}/api/antennes?jeton=faux`)).status).toBe(401);
  const stations = (await (await fetch(`http://${address}/api/stations`, { headers: { "x-jeton": "jeton-poste" } })).json()) as StationInfo[];
  expect(stations.map((station) => station.nodeId)).toEqual(["n-hk01"]);
  expect(stations[0]!.capturePoint?.name).toBe("Toit nord");
  expect(stations[0]!.sdr).toBe("hackrf");
  const presets = (await (await fetch(`http://${address}/api/antennes?jeton=jeton-poste`)).json()) as AntennaPreset[];
  expect(presets).toEqual([...ANTENNA_PRESETS]);
  expect(existsSync(join(sessionsDir, CAPTURE_POINTS_FILE))).toBe(true);
});

test("sans jeton, les deux routes répondent", async () => {
  const { address } = await serve(null);
  expect((await fetch(`http://${address}/api/stations`)).status).toBe(200);
  expect((await fetch(`http://${address}/api/antennes`)).status).toBe(200);
});

function linkCollecting(): { link: Link; received: ServerMessage[] } {
  const received: ServerMessage[] = [];
  return { link: { linkId: `lien-${Math.random()}`, origin: "socket", send: (message) => received.push(message) }, received };
}
