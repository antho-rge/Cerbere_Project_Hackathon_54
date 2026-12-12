import { expect, test } from "bun:test";
import type { DetectionMessage } from "../../src/shared/protocol.ts";
import { WIFI_CAPS, makeHarness, offset } from "./harness.ts";

const PC_CAPS = { ...WIFI_CAPS, radios: ["wifi", "wifi-monitor"] as ("wifi" | "wifi-monitor")[] };
const PARROT_MAC = "90:03:b7:11:22:33";

function accessPoint(nodeId: string, t: number): DetectionMessage {
  return { type: "detection", nodeId, t, freqHz: 2_437_000_000, bwHz: 20e6, rssiDb: -60, snrDb: 35, signature: "wifi", confidence: 0.9, source: "wifi-ap", mac: PARROT_MAC, ssid: "ANAFI-1" };
}

test("une piste par adresse MAC Wi-Fi donne une tâche amplitude qui porte l'adresse aux PC Wi-Fi", () => {
  const harness = makeHarness();
  const pc = harness.join("pc-1", { name: "PC", kind: "sdr", agentClass: "pc-wifi", caps: PC_CAPS }, offset(0, 0));
  const phone = harness.join("tel-1", { name: "Tel", kind: "phone", caps: WIFI_CAPS }, offset(100, 0));
  phone.send(accessPoint("tel-1", harness.now()));
  harness.advance(500);
  const task = pc.tasks().at(-1)!;
  expect(task).toMatchObject({ mode: "amplitude", mac: PARROT_MAC, centerHz: 2_437_000_000, trackId: "m-1" });
  expect(phone.tasks().length).toBe(0);
});

test("le suivi d'adresse nourrit la piste MAC avec le niveau des trames", () => {
  const harness = makeHarness();
  const pc = harness.join("pc-1", { name: "PC", kind: "sdr", agentClass: "pc-wifi", caps: PC_CAPS }, offset(0, 0));
  pc.send(accessPoint("pc-1", harness.now()));
  harness.advance(500);
  pc.send({ type: "amplitude", nodeId: "pc-1", t0: harness.now(), dtMs: 100, freqHz: 2_437_000_000, bwHz: 20e6, samplesDb: [-62, -61, -95, -63], noiseFloorDb: -95 });
  const track = harness.engine.state().tracks.find((candidate) => candidate.trackId === "m-1")!;
  expect(track.detectedBy).toContain("pc-1");
});

test("une piste Remote ID en Bluetooth seul ne donne pas de tâche par adresse", () => {
  const harness = makeHarness();
  const pc = harness.join("pc-1", { name: "PC", kind: "sdr", agentClass: "pc-wifi", caps: PC_CAPS }, offset(0, 0));
  pc.send({ type: "remoteid", nodeId: "pc-1", t: harness.now(), transport: "ble4", rssiDb: -70, mac: "60:60:1f:00:00:01", uasId: "1581F", drone: { lat: 48.7, lon: 6.2 } });
  harness.advance(500);
  expect(pc.tasks().every((task) => !task.mac)).toBe(true);
});

test("le simulateur suit l'adresse : seul le point d'accès demandé compte", () => {
  const harness = makeHarness(12);
  harness.engine.control({ action: "loadScenario", scenarioId: "mixte-24-58" });
  harness.advance(20_000);
  const pc = harness.engine.registry.all().find((record) => record.name === "PC Wi-Fi")!;
  expect(pc.task?.mac).toBe(harness.engine.world.truth().find((emitter) => emitter.emission === "wifi-parrot")!.mac);
}, 20_000);
