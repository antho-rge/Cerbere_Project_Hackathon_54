import { expect, test } from "bun:test";
import { Engine } from "../../src/server/engine.ts";
import type { StateMessage } from "../../src/shared/protocol.ts";
import { START } from "./harness.ts";

function runMixed(seconds: number) {
  let clock = START;
  const engine = new Engine(() => clock, 3);
  engine.control({ action: "loadScenario", scenarioId: "mixte-24-58" });
  const states: StateMessage[] = [];
  for (let elapsed = 0; elapsed < seconds * 1000; elapsed += 40) {
    clock += 40;
    engine.step();
    if (elapsed % 1000 === 0) states.push(engine.state());
  }
  return { engine, states };
}

test("scénario mixte 2,4 / 5,8 GHz : classes d'agents, pistes SDR et Wi-Fi, annonces, usurpation détectée", () => {
  const { engine, states } = runMixed(60);
  const last = states.at(-1)!;
  const classes = last.nodes.map((node) => node.agentClass).sort();
  expect(classes).toEqual(["pc-wifi", "phone-wifi", "phone-wifi", "phone-wifi", "phone-wifi", "sdr-wide", "sdr-wide"]);
  const bandTracks = last.tracks.filter((track) => track.trackId.startsWith("k-"));
  expect(bandTracks.some((track) => track.signature === "dji" && track.freqHz > 5.7e9)).toBe(true);
  expect(bandTracks.some((track) => track.signature === "dji" && track.freqHz < 2.5e9)).toBe(true);
  expect(bandTracks.some((track) => track.signature === "wifi")).toBe(true);
  expect(bandTracks.every((track) => track.freqHz > 2e9)).toBe(true);
  expect(states.some((state) => state.tracks.some((track) => (track.bearings ?? []).length > 0))).toBe(true);
  const wifiTracks = last.tracks.filter((track) => track.trackId.startsWith("m-"));
  expect(wifiTracks.some((track) => track.source === "wifi-ap" && track.label === "Anafi" && track.estimate !== null)).toBe(true);
  expect(wifiTracks.filter((track) => track.source === "remoteid").length).toBe(2);
  const truth = engine.world.truth();
  const spoofer = truth.find((emitter) => emitter.name === "Usurpateur")!;
  const honest = truth.find((emitter) => emitter.name === "DJI Mavic")!;
  expect(truth.find((emitter) => emitter.name === "Parrot Anafi")!.remoteId).toBeNull();
  const announced = last.announced!;
  expect(announced.map((drone) => drone.uasId).sort()).toEqual([spoofer.uasId!, honest.uasId!].sort());
  expect(announced.find((drone) => drone.uasId === spoofer.uasId)!.isSuspect).toBe(true);
  expect(states.every((state) => !(state.announced ?? []).some((drone) => drone.uasId === honest.uasId && drone.isSuspect))).toBe(true);
  expect(announced.every((drone) => drone.seenBy.length >= 3 && drone.trackId !== null && drone.isSimulated)).toBe(true);
  const phoneAgents = [...engine.world.agents.values()].filter((agent) => agent.agentClass === "phone-wifi");
  expect(phoneAgents.every((agent) => agent.task === null)).toBe(true);
});

test("commandes de simulation : setEmitterRemoteId, addAgent avec agentClass", () => {
  const { engine } = runMixed(1);
  const parrot = engine.world.truth().find((emitter) => emitter.name === "Parrot Anafi")!;
  expect(engine.control({ action: "setEmitterRemoteId", emitterId: parrot.emitterId, remoteId: { isEnabled: true, transport: "wifi-beacon", spoofOffsetM: 250 } })).toBe(true);
  expect(engine.world.truth().find((emitter) => emitter.emitterId === parrot.emitterId)!.remoteId).toEqual({ isEnabled: true, transport: "wifi-beacon", spoofOffsetM: 250 });
  expect(engine.control({ action: "setEmitterRemoteId", emitterId: "inconnu", remoteId: null })).toBe(false);
  expect(engine.control({ action: "addAgent", lat: 48.7152, lon: 6.2046, antenna: "omni", sdr: "none", agentClass: "pc-wifi" })).toBe(true);
  expect(engine.control({ action: "addEmitter", lat: 48.716, lon: 6.205, kind: "drone", emission: "dji58", altM: 60 })).toBe(true);
  const added = [...engine.world.agents.values()].at(-1)!;
  expect(added.agentClass).toBe("pc-wifi");
  expect(engine.world.truth().at(-1)!.remoteId).toEqual({ isEnabled: true, transport: "ble4", spoofOffsetM: 0 });
});
