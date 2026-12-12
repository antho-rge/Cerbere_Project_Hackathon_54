import { afterAll, beforeAll, expect, test } from "bun:test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { destination, distanceM } from "../../src/shared/geo.ts";
import type { ClientMessage, ServerMessage, StateMessage, TaskMessage } from "../../src/shared/protocol.ts";
import { startServer, type RunningServer } from "../../src/server/server.ts";

const CENTER = { lat: 48.7152, lon: 6.2046 };
const EMITTER = offset(-120, 60);
const NODE_OFFSETS: [number, number][] = [
  [-260, -210],
  [270, -230],
  [290, 240],
  [-240, 260],
  [40, 30],
];
const NOISE_DB = -60;
const ELRS_HZ = 866_000_000;

let running: RunningServer;

beforeAll(async () => {
  running = await startServer({ port: 0, hostname: "127.0.0.1", sessionsDir: mkdtempSync(join(tmpdir(), "sessions-")) });
});

afterAll(async () => {
  await running.stop();
});

function offset(eastM: number, northM: number): { lat: number; lon: number } {
  const east = destination(CENTER.lat, CENTER.lon, 90, eastM);
  return destination(east.lat, east.lon, 0, northM);
}

function connect(): Promise<WebSocket> {
  const socket = new WebSocket(`ws://127.0.0.1:${running.server.port}/ws`);
  return new Promise((resolve, reject) => {
    socket.onopen = () => resolve(socket);
    socket.onerror = () => reject(new Error("connexion WebSocket impossible"));
  });
}

function send(socket: WebSocket, message: ClientMessage): void {
  socket.send(JSON.stringify(message));
}

type FakeNode = { socket: WebSocket; tasks: TaskMessage[]; stop(): void };

async function fakeSdrNode(index: number, isFirstDetector: boolean): Promise<FakeNode> {
  const nodeId = `fake-${index}`;
  const position = offset(...NODE_OFFSETS[index]!);
  const distance = Math.hypot(distanceM(position.lat, position.lon, EMITTER.lat, EMITTER.lon), 40);
  const rssDb = 20 - 25 * Math.log10(distance);
  const socket = await connect();
  const tasks: TaskMessage[] = [];
  socket.onmessage = (event) => {
    const message = JSON.parse(String(event.data)) as ServerMessage;
    if (message.type === "task") tasks.push(message);
  };
  send(socket, {
    type: "hello",
    nodeId,
    name: `Faux ${index}`,
    kind: "sdr",
    caps: { sdr: "rtlsdr", fMinHz: 24e6, fMaxHz: 1.75e9, maxRateHz: 2.4e6, iq: true, calDbm: null },
  });
  send(socket, { type: "pose", nodeId, t: Date.now(), lat: position.lat, lon: position.lon, altM: 380, accM: 4 });
  send(socket, { type: "spectrum", nodeId, t: Date.now(), centerHz: ELRS_HZ, spanHz: 2.4e6, binsDb: [NOISE_DB, NOISE_DB], noiseFloorDb: NOISE_DB });
  const timer = setInterval(() => {
    const task = tasks.at(-1);
    const now = Date.now();
    send(socket, { type: "pose", nodeId, t: now, lat: position.lat, lon: position.lon, altM: 380, accM: 4 });
    if (!task || task.mode === "scan") {
      if (isFirstDetector) {
        send(socket, { type: "detection", nodeId, t: now, freqHz: ELRS_HZ, bwHz: 500_000, rssiDb: rssDb, snrDb: rssDb - NOISE_DB, signature: "elrs", confidence: 0.8 });
      }
      return;
    }
    const samplesDb = Array.from({ length: 10 }, (_, sample) => Math.round((rssDb + Math.sin(sample + index) * 0.5) * 10) / 10);
    send(socket, { type: "amplitude", nodeId, t0: now - 200, dtMs: 20, freqHz: task.centerHz, bwHz: task.spanHz, samplesDb });
  }, 200);
  return { socket, tasks, stop: () => clearInterval(timer) };
}

test("un faux nœud et un faux écran : une piste confirmée et localisée arrive", async () => {
  const screen = await connect();
  const states: StateMessage[] = [];
  let welcomeCount = 0;
  screen.onmessage = (event) => {
    const message = JSON.parse(String(event.data)) as ServerMessage;
    if (message.type === "state") states.push(message);
    if (message.type === "welcome") welcomeCount += 1;
  };
  send(screen, { type: "hello", nodeId: "ecran-1", name: "Écran", kind: "ui" });
  const pong = await new Promise<ServerMessage>((resolve) => {
    const probe = new WebSocket(`ws://127.0.0.1:${running.server.port}/ws`);
    probe.onopen = () => probe.send(JSON.stringify({ type: "ping", t0: 123 }));
    probe.onmessage = (event) => {
      resolve(JSON.parse(String(event.data)) as ServerMessage);
      probe.close();
    };
  });
  expect(pong.type).toBe("pong");

  const nodes = await Promise.all(NODE_OFFSETS.map((_, index) => fakeSdrNode(index, index === 0)));
  const deadline = Date.now() + 20_000;
  let confirmed: StateMessage["tracks"][number] | undefined;
  const latestConfirmed = () => states.at(-1)?.tracks.find((track) => track.status === "confirmed");
  while (Date.now() < deadline && !latestConfirmed()?.estimate) await Bun.sleep(250);
  await Bun.sleep(3_000);
  confirmed = latestConfirmed();
  for (const node of nodes) {
    node.stop();
    node.socket.close();
  }
  screen.close();

  expect(welcomeCount).toBe(1);
  expect(states.length).toBeGreaterThan(3);
  expect(states.at(-1)!.nodes.filter((node) => node.kind === "sdr").length).toBe(5);
  expect(confirmed).toBeDefined();
  expect(confirmed!.signature).toBe("elrs");
  expect(confirmed!.confirmedBy.length).toBeGreaterThanOrEqual(3);
  expect(nodes.filter((node) => node.tasks.some((task) => task.mode === "amplitude" || task.mode === "iq")).length).toBeGreaterThanOrEqual(4);
  expect(nodes.some((node) => node.tasks.some((task) => task.mode === "iq"))).toBe(true);
  const error = distanceM(confirmed!.estimate!.lat, confirmed!.estimate!.lon, EMITTER.lat, EMITTER.lon);
  expect(error).toBeLessThan(confirmed!.estimate!.cep90M + 50);
  expect(error).toBeLessThan(250);
}, 30_000);

test("les routes HTTP répondent", async () => {
  const info = (await (await fetch(`http://127.0.0.1:${running.server.port}/api/info`)).json()) as { protocol: number; scenarios: unknown[] };
  expect(info.protocol).toBe(1);
  expect(info.scenarios.length).toBe(5);
  const missing = await fetch(`http://127.0.0.1:${running.server.port}/../../package.json`);
  expect(missing.status).toBe(404);
  const qr = await fetch(`http://127.0.0.1:${running.server.port}/api/qr.svg?url=https://exemple.test`);
  expect(qr.headers.get("content-type")).toContain("svg");
});
