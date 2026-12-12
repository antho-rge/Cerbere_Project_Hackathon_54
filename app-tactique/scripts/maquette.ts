import page from "../src/client/index.html";
import { bytesToBase64, decodeClientMessage } from "../src/shared/codec.ts";
import { bearingDeg, destination, distanceM, fromLocal, makeLocalFrame, toLocal } from "../src/shared/geo.ts";
import type {
  ControlCommand,
  EventEntry,
  FusionParams,
  NodeState,
  ScenarioInfo,
  ServerMessage,
  SimEmitterState,
  SimParams,
  StateMessage,
  TrackState,
} from "../src/shared/protocol.ts";
import type { ServerWebSocket } from "bun";

const PORT = Number(process.env.PORT ?? 5173);
const ROOT = new URL("..", import.meta.url).pathname;
const CENTER = { lat: 48.6921, lon: 6.1844 };
const SCENARIOS: ScenarioInfo[] = [
  { id: "traversee", title: "Traversée", summary: "Un drone ELRS traverse la zone du nord-ouest au sud-est." },
  { id: "stationnaire", title: "Stationnaire et pilote", summary: "Un drone en vol stationnaire et son pilote au sol." },
  { id: "deux-drones", title: "Deux drones", summary: "Un ELRS 868 et un DJI 2,4 GHz en même temps." },
  { id: "noeud-tombe", title: "Nœud qui tombe", summary: "Un nœud perd la liaison au milieu de la poursuite." },
];

type Socket = ServerWebSocket<{ nodeId: string | null }>;
type SimNode = NodeState & { failed?: boolean };

const sockets = new Set<Socket>();
let center = { ...CENTER };
let scenarioId = "traversee";
let tick = 0;
let isRecording = false;
let recordCount = 0;
const events: EventEntry[] = [];
const simParams: SimParams = {
  noiseFloorDb: -95,
  shadowingSigmaDb: 6,
  shadowingCorrM: 40,
  pathLossExponent: 2.4,
  calibrationSigmaDb: 2,
  compassErrorDeg: 8,
  packetLoss: 0.02,
  latencyMeanMs: 80,
  latencyJitterMs: 40,
  timeScale: 1,
};
const fusionParams: FusionParams = {
  pathLossExponent: 2.4,
  shadowingSigmaDb: 6,
  bearingSigmaFloorDeg: 8,
  forgetting: 0.85,
  rssTemperature: 1,
  useRss: true,
  useBearings: true,
  maxSpeedMs: 25,
  assumedAltM: 60,
  cellM: 10,
};

const nodes = new Map<string, SimNode>();
const emitters = new Map<string, SimEmitterState>();
const trails = new Map<string, [number, number][]>();
const virtualSdr = new Set<string>();

function log(level: EventEntry["level"], text: string): void {
  events.push({ t: Date.now(), level, text });
  if (events.length > 60) events.shift();
}

function placeNode(nodeId: string, name: string, kind: NodeState["kind"], east: number, north: number, directive: boolean): SimNode {
  const frame = makeLocalFrame(center.lat, center.lon);
  const point = fromLocal(frame, east, north);
  return {
    nodeId,
    name,
    kind,
    lat: point.lat,
    lon: point.lon,
    altM: 215,
    headingDeg: bearingDeg(point.lat, point.lon, center.lat, center.lon),
    pitchDeg: kind === "central" ? 0 : -4,
    lastSeenMs: 200,
    rssiDb: null,
    mode: "scan",
    clockOffsetMs: Math.round(Math.random() * 60 - 30),
    accM: kind === "central" ? 2 : 4 + Math.random() * 6,
    headingAccDeg: directive ? 12 : 20,
    noiseFloorDb: kind === "central" ? -104 : -95,
    online: true,
    isSimulated: true,
    caps: {
      sdr: kind === "central" ? "rsa306b" : "rtlsdr",
      fMinHz: 24e6,
      fMaxHz: kind === "central" ? 6.2e9 : 1.75e9,
      antenna: directive ? { kind: "directive", gainDbi: 9, beamwidthDeg: 60, frontBackDb: 18 } : { kind: "omni", gainDbi: 2, beamwidthDeg: 360, frontBackDb: 0 },
    },
    aimAzimuthDeg: null,
    taskCenterHz: 868e6,
  };
}

function loadScenario(id: string): void {
  scenarioId = id;
  for (const [key, node] of nodes) if (node.isSimulated) nodes.delete(key);
  emitters.clear();
  trails.clear();
  const placed = [
    placeNode("s-alpha", "Alpha", "sim", -320, 210, true),
    placeNode("s-bravo", "Bravo", "sim", 340, 260, false),
    placeNode("s-charlie", "Charlie", "sim", 60, -360, true),
    placeNode("c-poste", "Poste central", "central", -80, -40, false),
  ];
  for (const node of placed) nodes.set(node.nodeId, node);
  emitters.set("e-drone", {
    emitterId: "e-drone",
    name: "Drone ELRS",
    kind: "drone",
    emission: "elrs868",
    lat: center.lat,
    lon: center.lon,
    altM: 60,
    speedMs: 8,
    isActive: true,
    linkedTo: id === "stationnaire" ? "e-pilote" : null,
  });
  if (id === "stationnaire") {
    const pilot = fromLocal(makeLocalFrame(center.lat, center.lon), -200, -260);
    emitters.set("e-pilote", { emitterId: "e-pilote", name: "Pilote", kind: "pilot", emission: "elrs868", lat: pilot.lat, lon: pilot.lon, altM: 1.5, speedMs: 0, isActive: true });
  }
  if (id === "deux-drones") {
    emitters.set("e-dji", { emitterId: "e-dji", name: "Drone DJI", kind: "drone", emission: "dji24", lat: center.lat, lon: center.lon, altM: 90, speedMs: 6, isActive: true });
  }
  log("info", `Scénario chargé : ${SCENARIOS.find((s) => s.id === id)?.title ?? id}`);
}

function moveEmitters(): void {
  const frame = makeLocalFrame(center.lat, center.lon);
  const t = tick / 5;
  for (const emitter of emitters.values()) {
    if (emitter.kind === "pilot") continue;
    let x = 0;
    let y = 0;
    if (emitter.emitterId === "e-dji") {
      x = 250 * Math.cos(t / 14);
      y = -150 + 120 * Math.sin(t / 9);
    } else if (scenarioId === "stationnaire") {
      x = 80 + 10 * Math.sin(t / 3);
      y = 120 + 10 * Math.cos(t / 4);
    } else {
      const phase = ((t * 6) % 1100) - 550;
      x = phase;
      y = -phase * 0.55 + 60 * Math.sin(t / 10);
    }
    const point = fromLocal(frame, x, y);
    emitter.lat = point.lat;
    emitter.lon = point.lon;
  }
}

function gaussianHeatmap(lat: number, lon: number, sigmaM: number): TrackState["heatmap"] {
  const cols = 80;
  const rows = 80;
  const cellM = 12;
  const frame = makeLocalFrame(center.lat, center.lon);
  const origin = fromLocal(frame, -cols * cellM * 0.5, -rows * cellM * 0.5);
  const originFrame = makeLocalFrame(origin.lat, origin.lon);
  const target = toLocal(originFrame, lat, lon);
  const ghost = { x: target.x + 260, y: target.y - 140 };
  const values = new Uint8Array(cols * rows);
  for (let row = 0; row < rows; row += 1) {
    for (let col = 0; col < cols; col += 1) {
      const x = (col + 0.5) * cellM;
      const y = (row + 0.5) * cellM;
      const main = Math.exp(-((x - target.x) ** 2 + ((y - target.y) * 1.4) ** 2) / (2 * sigmaM * sigmaM));
      const side = 0.35 * Math.exp(-((x - ghost.x) ** 2 + (y - ghost.y) ** 2) / (2 * (sigmaM * 1.4) ** 2));
      values[row * cols + col] = Math.round(255 * Math.min(1, main + side));
    }
  }
  return { originLat: origin.lat, originLon: origin.lon, cellM, cols, rows, valuesB64: bytesToBase64(values) };
}

function updateNodes(): void {
  const drone = emitters.get("e-drone");
  for (const node of nodes.values()) {
    if (node.lat === null || node.lon === null) continue;
    if (node.kind === "phone" && node.online === false && node.lastSeenMs > 20000) {
      nodes.delete(node.nodeId);
      continue;
    }
    if (node.failed) {
      node.lastSeenMs += 200;
      node.online = node.lastSeenMs < 15000;
      continue;
    }
    node.lastSeenMs = node.kind === "phone" ? node.lastSeenMs + 200 : 150 + Math.random() * 300;
    const hasRadio = node.kind !== "phone" || virtualSdr.has(node.nodeId);
    if (!drone || !hasRadio) {
      node.rssiDb = node.kind === "phone" ? null : node.noiseFloorDb ?? -95;
      continue;
    }
    const d = distanceM(node.lat, node.lon, drone.lat, drone.lon);
    const azimuth = bearingDeg(node.lat, node.lon, drone.lat, drone.lon);
    const offAxis = Math.abs(((azimuth - (node.aimAzimuthDeg ?? node.headingDeg ?? 0) + 540) % 360) - 180);
    const directiveLoss = node.caps?.antenna?.kind === "directive" || node.kind === "phone" ? Math.min(18, 12 * (offAxis / 60) ** 2) : 0;
    node.rssiDb = Math.round((-20 - 10 * simParams.pathLossExponent * Math.log10(Math.max(d, 5)) - directiveLoss + (Math.random() - 0.5) * 4) * 10) / 10;
    if (node.isSimulated && node.caps?.antenna?.kind === "directive") node.headingDeg = (azimuth + Math.sin(tick / 9) * 25 + 360) % 360;
  }
  const strongest = [...nodes.values()].filter((n) => n.rssiDb !== null && !n.failed && n.kind !== "phone").sort((a, b) => (b.rssiDb ?? -200) - (a.rssiDb ?? -200))[0];
  for (const node of nodes.values()) node.mode = node === strongest ? "iq" : drone ? "amplitude" : "scan";
  if (scenarioId === "noeud-tombe" && tick === 150) {
    const bravo = nodes.get("s-bravo");
    if (bravo) {
      bravo.failed = true;
      log("warning", "Bravo ne répond plus");
    }
  }
}

function buildTracks(): TrackState[] {
  const result: TrackState[] = [];
  for (const emitter of emitters.values()) {
    if (!emitter.isActive || emitter.kind === "pilot") continue;
    const sigma = 35 + 30 * (1 + Math.sin(tick / 25));
    const frame = makeLocalFrame(emitter.lat, emitter.lon);
    const noise = fromLocal(frame, (Math.random() - 0.5) * sigma * 0.8, (Math.random() - 0.5) * sigma * 0.8);
    const trail = trails.get(emitter.emitterId) ?? [];
    trail.push([Math.round(noise.lon * 1e6) / 1e6, Math.round(noise.lat * 1e6) / 1e6]);
    if (trail.length > 40) trail.shift();
    trails.set(emitter.emitterId, trail);
    const directives = [...nodes.values()].filter((n) => n.caps?.antenna?.kind === "directive" && n.lat !== null && n.lon !== null && !n.failed);
    const isDji = emitter.emission === "dji24";
    result.push({
      trackId: `k-${emitter.emitterId}`,
      freqHz: isDji ? 2_437_000_000 : 868_400_000,
      signature: isDji ? "dji" : "elrs",
      confirmedBy: ["s-alpha", "s-bravo", "c-poste"],
      detectedBy: ["s-alpha", "s-bravo", "s-charlie", "c-poste"],
      status: tick > 15 ? "confirmed" : "candidate",
      iqNodeId: "c-poste",
      estimate: { lat: noise.lat, lon: noise.lon, cep50M: Math.round(sigma), cep90M: Math.round(sigma * 2.15), ellipse: { majorM: Math.round(sigma * 2.6), minorM: Math.round(sigma * 1.5), angleDeg: 35 } },
      heatmap: gaussianHeatmap(noise.lat, noise.lon, sigma * 1.2),
      trail: [...trail],
      bearings: directives.map((n) => ({
        nodeId: n.nodeId,
        lat: n.lat!,
        lon: n.lon!,
        azimuthDeg: (bearingDeg(n.lat!, n.lon!, emitter.lat, emitter.lon) + (Math.random() - 0.5) * 10 + 360) % 360,
        sigmaDeg: 9,
        ageMs: 800,
      })),
      errorM: Math.round(distanceM(noise.lat, noise.lon, emitter.lat, emitter.lon)),
      truthEmitterId: emitter.emitterId,
      firstSeenT: Date.now() - tick * 200,
    });
  }
  return result;
}

function buildState(): StateMessage {
  return {
    type: "state",
    t: Date.now(),
    nodes: [...nodes.values()].map(({ failed: _failed, ...node }) => node),
    tracks: buildTracks(),
    sim: {
      isEnabled: true,
      scenarioId,
      centerLat: center.lat,
      centerLon: center.lon,
      emitters: [...emitters.values()],
      params: simParams,
      agentPaths: {},
      emitterPaths: {},
    },
    fusion: fusionParams,
    events: [...events],
    replay: { isReplaying: false, file: null, positionMs: 0, durationMs: 0, speed: 1, isPaused: false },
    recording: { file: isRecording ? "sessions/maquette.jsonl" : null, messageCount: recordCount },
  };
}

function spectrumFor(node: SimNode): ServerMessage {
  const bins = 256;
  const floor = node.noiseFloorDb ?? -95;
  const binsDb: number[] = [];
  const hop = Math.floor(Math.random() * bins);
  for (let index = 0; index < bins; index += 1) {
    let value = floor + (Math.random() - 0.5) * 3;
    if (Math.abs(index - hop) < 3 && node.rssiDb !== null) value = Math.max(value, node.rssiDb - Math.abs(index - hop) * 4);
    if (Math.abs(index - 60) < 2 && tick % 25 < 3) value = Math.max(value, floor + 25);
    binsDb.push(Math.round(value * 10) / 10);
  }
  return { type: "spectrumRelay", nodeId: node.nodeId, t: Date.now(), centerHz: 868_000_000, spanHz: 2_400_000, binsDb, noiseFloorDb: floor };
}

function broadcast(message: ServerMessage): void {
  const raw = JSON.stringify(message);
  for (const socket of sockets) socket.send(raw);
}

function applyControl(command: ControlCommand): void {
  log("info", `Commande : ${command.action}`);
  switch (command.action) {
    case "loadScenario":
      loadScenario(command.scenarioId);
      return;
    case "recenter":
      center = { lat: command.lat, lon: command.lon };
      loadScenario(scenarioId);
      return;
    case "addAgent": {
      const id = `s-${Math.random().toString(16).slice(2, 6)}`;
      const node = placeNode(id, `Agent ${id.slice(2)}`, "sim", 0, 0, command.antenna === "directive");
      node.lat = command.lat;
      node.lon = command.lon;
      nodes.set(id, node);
      return;
    }
    case "moveAgent": {
      const node = nodes.get(command.nodeId);
      if (node) Object.assign(node, { lat: command.lat, lon: command.lon });
      return;
    }
    case "removeAgent":
      nodes.delete(command.nodeId);
      return;
    case "failAgent": {
      const node = nodes.get(command.nodeId);
      if (node) Object.assign(node, { failed: command.isFailed, online: !command.isFailed, lastSeenMs: 0 });
      return;
    }
    case "setAgentHeading": {
      const node = nodes.get(command.nodeId);
      if (node) node.headingDeg = command.headingDeg;
      return;
    }
    case "addEmitter": {
      const id = `e-${Math.random().toString(16).slice(2, 6)}`;
      emitters.set(id, { emitterId: id, name: command.kind === "drone" ? "Drone ajouté" : "Pilote ajouté", kind: command.kind, emission: command.emission, lat: command.lat, lon: command.lon, altM: command.altM, speedMs: 0, isActive: true });
      return;
    }
    case "moveEmitter": {
      const emitter = emitters.get(command.emitterId);
      if (emitter) Object.assign(emitter, { lat: command.lat, lon: command.lon });
      return;
    }
    case "removeEmitter":
      emitters.delete(command.emitterId);
      return;
    case "setSimParams":
      Object.assign(simParams, command.params);
      return;
    case "setFusionParams":
      Object.assign(fusionParams, command.params);
      return;
    case "attachVirtualSdr":
      virtualSdr.add(command.phoneNodeId);
      return;
    case "detachVirtualSdr":
      virtualSdr.delete(command.phoneNodeId);
      return;
    case "startRecording":
      isRecording = true;
      return;
    case "stopRecording":
      isRecording = false;
      return;
    case "resetTracks":
      trails.clear();
      return;
    default:
      return;
  }
}

function handleMessage(socket: Socket, raw: string): void {
  const decoded = decodeClientMessage(raw);
  if (!decoded.ok) {
    socket.send(JSON.stringify({ type: "error", reason: decoded.reason }));
    return;
  }
  const message = decoded.message;
  if (isRecording) recordCount += 1;
  switch (message.type) {
    case "ping":
      socket.send(JSON.stringify({ type: "pong", t0: message.t0, t1: Date.now(), t2: Date.now() }));
      return;
    case "hello":
      socket.data.nodeId = message.nodeId;
      socket.send(JSON.stringify({ type: "welcome", nodeId: message.nodeId, serverT: Date.now(), protocol: 1, publicUrl: null, scenarios: SCENARIOS }));
      if (message.kind === "phone") {
        const existing = nodes.get(message.nodeId);
        nodes.set(message.nodeId, {
          ...(existing ?? placeNode(message.nodeId, message.name, "phone", 0, 0, false)),
          name: message.name,
          kind: "phone",
          isSimulated: false,
          lat: existing?.lat ?? null,
          lon: existing?.lon ?? null,
          lastSeenMs: 0,
          online: true,
        });
        log("info", `${message.name} connecté`);
      }
      return;
    case "pose": {
      const node = nodes.get(message.nodeId);
      if (!node) return;
      Object.assign(node, {
        lat: message.lat,
        lon: message.lon,
        altM: message.altM ?? null,
        accM: message.accM ?? null,
        headingDeg: message.headingDeg ?? null,
        pitchDeg: message.pitchDeg ?? null,
        headingAccDeg: message.headingAccDeg ?? null,
        aimAzimuthDeg: message.aimAzimuthDeg ?? null,
        lastSeenMs: 0,
        lastPoseMs: 0,
      });
      return;
    }
    case "bearing":
      log("detection", `Relèvement reçu : ${Math.round(message.azimuthDeg)}° ±${Math.round(message.sigmaDeg)}°`);
      return;
    case "control":
      applyControl(message.command);
      return;
    default:
      return;
  }
}

loadScenario("traversee");

const server = Bun.serve<{ nodeId: string | null }>({
  port: PORT,
  hostname: "0.0.0.0",
  development: true,
  routes: {
    "/": page,
    "/api/info": () => Response.json({ publicUrl: null, lanUrl: null }),
    "/api/sessions": () => Response.json([{ file: "exemple.jsonl", sizeBytes: 0, modifiedAt: 0 }]),
  },
  async fetch(request, srv) {
    const url = new URL(request.url);
    if (url.pathname === "/ws") {
      if (srv.upgrade(request, { data: { nodeId: null } })) return undefined;
      return new Response("upgrade attendu", { status: 400 });
    }
    const file = Bun.file(`${ROOT}public${decodeURIComponent(url.pathname)}`);
    if (!url.pathname.includes("..") && (await file.exists())) return new Response(file);
    return new Response("introuvable", { status: 404 });
  },
  websocket: {
    open(socket) {
      sockets.add(socket);
    },
    message(socket, raw) {
      handleMessage(socket, String(raw));
    },
    close(socket) {
      sockets.delete(socket);
      const nodeId = socket.data.nodeId;
      const node = nodeId ? nodes.get(nodeId) : undefined;
      if (node && node.kind === "phone") {
        node.online = false;
        node.rssiDb = null;
      }
    },
  },
});

setInterval(() => {
  tick += 1;
  moveEmitters();
  updateNodes();
  broadcast(buildState());
  if (tick % 2 === 0) for (const node of nodes.values()) if (node.kind !== "phone" && !node.failed) broadcast(spectrumFor(node));
  if (tick === 16) log("alert", "Piste confirmée : ELRS 868,4 MHz par 3 nœuds");
}, 200);

console.log(`Maquette : http://localhost:${server.port}/`);
