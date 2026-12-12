import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Engine } from "../../src/server/engine.ts";
import { Recorder, ReplayRun, attachRecorder, parseSession } from "../../src/server/recording.ts";
import type { Link } from "../../src/server/link.ts";
import type { ServerMessage, StateMessage, TaskMessage } from "../../src/shared/protocol.ts";

const START = 1_765_500_000_000;

function simulate(scenarioId: string, seconds: number, seed = 3, onStep?: (engine: Engine, elapsedMs: number) => void) {
  let clock = START;
  const engine = new Engine(() => clock, seed);
  engine.control({ action: "loadScenario", scenarioId });
  const states: StateMessage[] = [];
  for (let elapsed = 0; elapsed < seconds * 1000; elapsed += 40) {
    clock += 40;
    engine.step();
    onStep?.(engine, elapsed);
    if (elapsed % 1000 === 0) states.push(engine.state());
  }
  return { engine, states, advance: (ms: number) => (clock += ms) };
}

test("traversée : scan, détection, vérification par tous, confirmation, I/Q au plus fort", () => {
  const { engine, states } = simulate("traversee", 20);
  const confirmedAt = states.findIndex((state) => state.tracks.some((track) => track.status === "confirmed"));
  expect(confirmedAt).toBeGreaterThanOrEqual(0);
  expect(confirmedAt).toBeLessThan(8);
  const track = states.at(-1)!.tracks[0]!;
  expect(track.signature).toBe("elrs");
  expect(track.confirmedBy.length).toBeGreaterThanOrEqual(3);
  expect(track.iqNodeId).not.toBeNull();
  const modes = states.at(-1)!.nodes.map((node) => node.mode);
  expect(modes.filter((mode) => mode === "iq").length).toBe(1);
  expect(modes.filter((mode) => mode === "amplitude").length).toBeGreaterThanOrEqual(2);
  expect(track.estimate).not.toBeNull();
  expect(track.errorM).not.toBeNull();
  const texts = engine.events.recent().map((entry) => entry.text).join("\n");
  expect(texts).toContain("Vérification demandée à tous");
  expect(texts).toContain("CONFIRMÉE");
});

test("stationnaire et pilote : erreur bornée et honnête après 40 s", () => {
  const { states } = simulate("stationnaire-pilote", 40, 2);
  const late = states.slice(-10).flatMap((state) => state.tracks).filter((track) => track.estimate && track.errorM !== null);
  expect(late.length).toBeGreaterThan(5);
  const inside = late.filter((track) => track.errorM! <= track.estimate!.cep90M).length;
  expect(inside / late.length).toBeGreaterThanOrEqual(0.5);
});

test("deux drones : le DJI 2,4 GHz n'est confirmé que par des récepteurs qui montent à 2,4 GHz", () => {
  const { states } = simulate("deux-drones", 45, 4);
  const last = states.at(-1)!;
  const dji = states.flatMap((state) => state.tracks).find((track) => track.signature === "dji" && track.status === "confirmed");
  expect(dji).toBeDefined();
  const wideband = new Set(last.nodes.filter((node) => (node.caps?.fMaxHz ?? 0) > 2.5e9).map((node) => node.nodeId));
  expect(dji!.confirmedBy.every((nodeId) => wideband.has(nodeId))).toBe(true);
  expect(last.tracks.some((track) => track.signature === "elrs")).toBe(true);
});

test("nœud qui tombe : signalé perdu puis de retour, la piste tient", () => {
  const { engine, states } = simulate("noeud-tombe", 70, 5);
  const texts = engine.events.recent().map((entry) => entry.text).join("\n");
  expect(texts).toContain("Bravo ne répond plus");
  expect(texts).toContain("Bravo perdu");
  expect(texts).toContain("Bravo revient en ligne");
  const during = states[40]!;
  expect(during.nodes.find((node) => node.name === "Bravo")!.online).toBe(false);
  expect(during.tracks.some((track) => track.status === "confirmed")).toBe(true);
  expect(states.at(-1)!.nodes.find((node) => node.name === "Bravo")!.online).toBe(true);
});

test("commandes de simulation : ajout, déplacement, panne, recentrage, SDR virtuel sur un vrai téléphone", () => {
  const { engine, advance } = simulate("traversee", 2);
  const step = (ms: number) => {
    for (let elapsed = 0; elapsed < ms; elapsed += 40) {
      advance(40);
      engine.step();
    }
  };
  expect(engine.control({ action: "addAgent", lat: 48.716, lon: 6.205, antenna: "directive", sdr: "hackrf" })).toBe(true);
  expect(engine.control({ action: "addEmitter", lat: 48.7155, lon: 6.2049, kind: "pilot", emission: "crossfire", altM: 1.5 })).toBe(true);
  step(1500);
  const added = engine.state().nodes.find((node) => node.name === "Foxtrot");
  expect(added?.caps?.antenna?.kind).toBe("directive");
  expect(engine.control({ action: "removeAgent", nodeId: added!.nodeId })).toBe(true);
  expect(engine.state().nodes.some((node) => node.name === "Foxtrot")).toBe(false);

  const sent: ServerMessage[] = [];
  const phone: Link = { linkId: "phone-link", origin: "socket", send: (message) => sent.push(message) };
  const far = { lat: 45.7578, lon: 4.832 };
  engine.receive(phone, { type: "hello", nodeId: "tel-1", name: "Tom", kind: "phone" });
  engine.receive(phone, { type: "pose", nodeId: "tel-1", t: START, lat: far.lat, lon: far.lon, headingDeg: 90, aimAzimuthDeg: 90 });
  expect(engine.control({ action: "attachVirtualSdr", phoneNodeId: "tel-1", antenna: "directive" })).toBe(true);
  expect(engine.world.center.lat).toBeCloseTo(far.lat, 6);
  step(4000);
  const virtual = engine.state().nodes.find((node) => node.nodeId === "v-tel-1")!;
  expect(virtual.kind).toBe("sdr");
  expect(virtual.pairedWith).toBe("tel-1");
  expect(virtual.lat).toBeCloseTo(far.lat, 6);
  expect(virtual.isSimulated).toBe(true);
  const emitter = engine.world.truth()[0]!;
  expect(Math.abs(emitter.lat - far.lat)).toBeLessThan(0.02);
  expect(engine.control({ action: "detachVirtualSdr", phoneNodeId: "tel-1" })).toBe(true);
  expect(engine.control({ action: "setSimParams", params: { noiseFloorDb: -50, timeScale: 50 } })).toBe(true);
  expect(engine.world.params.timeScale).toBe(10);
  expect(engine.control({ action: "setFusionParams", params: { cellM: 1 } })).toBe(true);
  expect(engine.orchestrator.fusionParams.cellM).toBe(5);
  expect(engine.control({ action: "loadScenario", scenarioId: "inconnu" })).toBe(false);
});

test("un nœud réel reçoit d'abord une tâche scan avec un plan de balayage", () => {
  let clock = START;
  const engine = new Engine(() => clock, 1);
  const received: ServerMessage[] = [];
  const link: Link = { linkId: "rtl", origin: "socket", send: (message) => received.push(message) };
  engine.receive(link, { type: "hello", nodeId: "n-1", name: "Alpha", kind: "sdr", caps: { fMinHz: 24e6, fMaxHz: 1.75e9 } });
  clock += 300;
  engine.step();
  const task = received.find((message): message is TaskMessage => message.type === "task");
  expect(task?.mode).toBe("scan");
  expect(task?.scanPlanHz?.some(([low]) => low >= 2.4e9)).toBe(false);
  expect(engine.receive({ ...link, linkId: "autre" }, { type: "pose", nodeId: "n-1", t: clock, lat: 48, lon: 6 })).toBe(false);
});

test("enregistrement JSONL puis rejeu : la piste confirmée réapparaît", () => {
  const directory = mkdtempSync(join(tmpdir(), "rejeu-"));
  const file = join(directory, "essai.jsonl");
  let recorder: Recorder | null = null;
  simulate("traversee", 25, 3, (engine, elapsed) => {
    if (!recorder) {
      recorder = new Recorder(file, { startedAt: engine.now(), scenarioId: "traversee", center: engine.world.center });
      attachRecorder(engine, recorder);
    }
    if (elapsed % 1000 === 0) recorder.truth(engine.world.truth(), engine.now());
  });
  recorder!.flush();
  const lines = parseSession(readFileSync(file, "utf8"));
  expect(lines[0]!.kind).toBe("header");
  expect(lines.filter((line) => line.kind === "msg").length).toBeGreaterThan(500);
  const run = new ReplayRun(file, 1);
  let realNow = 0;
  while (!run.isFinished) {
    realNow += 40;
    run.step(realNow);
  }
  const state = run.engine.state();
  expect(state.tracks.some((track) => track.status === "confirmed")).toBe(true);
  expect(state.nodes.length).toBe(5);
  expect(state.tracks[0]!.errorM).not.toBeNull();
  expect(run.status().isPaused).toBe(true);
});

test("SDR virtuel sur une simulation vide : un scénario est chargé autour du téléphone et le téléphone reçoit le signal", () => {
  let clock = START;
  const engine = new Engine(() => clock, 8);
  const sent: ServerMessage[] = [];
  const phone: Link = { linkId: "tel", origin: "socket", send: (message) => sent.push(message) };
  const feeds: string[] = [];
  engine.listener = { feed: (message, pairedWith) => feeds.push(`${message.nodeId}>${pairedWith}`) };
  engine.receive(phone, { type: "hello", nodeId: "tel-2", name: "Opérateur", kind: "phone" });
  engine.receive(phone, { type: "pose", nodeId: "tel-2", t: START, lat: 43.6, lon: 1.44, headingDeg: 0 });
  expect(engine.control({ action: "attachVirtualSdr", phoneNodeId: "tel-2", antenna: "omni" })).toBe(true);
  expect(engine.world.scenarioId).toBe("traversee");
  expect(engine.world.center.lat).toBeCloseTo(43.6, 6);
  for (let elapsed = 0; elapsed < 15_000; elapsed += 40) {
    clock += 40;
    engine.step();
  }
  expect(engine.state().tracks.some((track) => track.status === "confirmed")).toBe(true);
  expect(feeds).toContain("v-tel-2>tel-2");
});
