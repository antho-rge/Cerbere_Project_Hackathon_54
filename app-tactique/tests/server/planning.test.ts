import { expect, test } from "bun:test";
import { WIFI_CAPS, makeHarness, offset } from "./harness.ts";

test("planification par capacité : aucune tâche radio vers un nœud qui ne peut pas s'accorder", () => {
  const harness = makeHarness();
  const phone = harness.join("tel", { name: "Tel", kind: "phone", caps: WIFI_CAPS }, offset(0, 0));
  const pc = harness.join("pc", { name: "PC", kind: "sdr", caps: WIFI_CAPS }, offset(100, 0));
  const hackrf = harness.join("hack", { name: "HackRF", kind: "sdr", caps: { sdr: "hackrf", fMinHz: 1e6, fMaxHz: 6e9, maxRateHz: 20e6 } }, offset(0, 100));
  const rtl = harness.join("rtl", { name: "RTL", kind: "sdr", caps: { sdr: "rtlsdr", fMinHz: 24e6, fMaxHz: 1.75e9, maxRateHz: 2.4e6 } }, offset(100, 100));
  harness.advance(300);
  expect(phone.tasks().length).toBe(0);
  const hackrfScan = hackrf.tasks()[0]!;
  expect(hackrfScan.scanPlanHz!.map(([low]) => low)).toEqual([2_400_000_000, 5_725_000_000]);
  expect(rtl.tasks()[0]!.scanPlanHz!.every(([, high]) => high < 1e9)).toBe(true);
  hackrf.send({ type: "detection", nodeId: "hack", t: harness.now(), freqHz: 2_430_000_000, bwHz: 10e6, rssiDb: -30, snrDb: 25, signature: "dji", confidence: 0.8 });
  harness.advance(600);
  expect(hackrf.tasks().at(-1)!.mode).toBe("amplitude");
  expect(pc.tasks().every((task) => task.mode === "scan")).toBe(true);
  expect(rtl.tasks().every((task) => task.mode === "scan")).toBe(true);
  expect(phone.tasks().length).toBe(0);
  pc.send({ type: "detection", nodeId: "pc", t: harness.now(), freqHz: 2_437_000_000, bwHz: 20e6, rssiDb: -60, snrDb: 35, signature: "wifi", confidence: 0.9 });
  harness.advance(4_600);
  expect(pc.tasks().some((task) => task.mode === "amplitude" && task.centerHz >= 2.4e9 && task.centerHz <= 2.4835e9)).toBe(true);
  expect(phone.tasks().length).toBe(0);
  const nodes = harness.engine.state().nodes;
  expect(Object.fromEntries(nodes.map((node) => [node.nodeId, node.agentClass]))).toEqual({ tel: "phone-wifi", pc: "pc-wifi", hack: "sdr-wide", rtl: "sdr-narrow" });
});

test("un téléphone déconnecté est retiré après 60 s", () => {
  const harness = makeHarness();
  const phone = harness.join("tel", { name: "Tel", kind: "phone", caps: WIFI_CAPS }, offset(0, 0));
  harness.advance(500);
  harness.engine.disconnect(phone.link);
  harness.advance(30_000);
  expect(harness.engine.state().nodes.find((node) => node.nodeId === "tel")?.online).toBe(false);
  harness.advance(31_000);
  expect(harness.engine.state().nodes.some((node) => node.nodeId === "tel")).toBe(false);
  expect(harness.engine.events.recent().some((entry) => entry.text === "Tel retiré : aucune nouvelle depuis 60 s")).toBe(true);
});

test("rssiDb d'un nœud : détection et flux d'amplitude ramenés à la même échelle", () => {
  const harness = makeHarness();
  const rtl = harness.join("rtl", { name: "RTL", kind: "sdr", caps: { sdr: "rtlsdr", fMinHz: 24e6, fMaxHz: 1.75e9, maxRateHz: 2.4e6 } }, offset(0, 0));
  rtl.send({ type: "spectrum", nodeId: "rtl", t: harness.now(), centerHz: 868e6, spanHz: 2.4e6, binsDb: [-60, -60, -30], noiseFloorDb: -60 });
  rtl.send({ type: "detection", nodeId: "rtl", t: harness.now(), freqHz: 868.4e6, bwHz: 500e3, rssiDb: -30, snrDb: 30, signature: "elrs", confidence: 0.8 });
  const fromDetection = harness.engine.state().nodes[0]!.rssiDb;
  rtl.send({ type: "amplitude", nodeId: "rtl", t0: harness.now(), dtMs: 20, freqHz: 868.4e6, bwHz: 2.4e6, samplesDb: Array(20).fill(-10), noiseFloorDb: -40 });
  const fromAmplitude = harness.engine.state().nodes[0]!.rssiDb;
  expect(fromDetection).toBe(-30);
  expect(fromAmplitude).toBe(-30);
  expect(harness.engine.state().nodes[0]!.noiseFloorDb).toBe(-60);
  const wifi = harness.join("pc", { name: "PC", kind: "sdr", caps: WIFI_CAPS }, offset(0, 0));
  wifi.send({ type: "remoteid", nodeId: "pc", t: harness.now(), transport: "ble4", rssiDb: -77, uasId: "X" });
  expect(harness.engine.state().nodes.find((node) => node.nodeId === "pc")!.rssiDb).toBe(-77);
});
