import { expect, test } from "bun:test";
import { fallbackCatalogue } from "../../src/server/catalogue/fallbackCatalogue.ts";
import { DroneRegistry, type DroneSnapshot } from "../../src/server/drones/droneRegistry.ts";
import { MemoryDroneStore } from "../../src/server/drones/droneStore.ts";
import { EventLog } from "../../src/server/events.ts";
import type { AnnouncedDrone, TrackState } from "../../src/shared/protocol.ts";
import { DJI_MAC, DJI_UAS_ID, announcement, bandTrack, macTrack } from "./droneFixtures.ts";
import { makeHarness } from "./harness.ts";

function makeRegistry(store = new MemoryDroneStore()) {
  let clock = 1_765_500_000_000;
  const registry = new DroneRegistry(store, fallbackCatalogue(), new EventLog(() => clock), () => clock);
  const step = (tracks: TrackState[], announced: AnnouncedDrone[] = []) => {
    clock += 1_000;
    const snapshot: DroneSnapshot = { tracks, announced, isSimulatedNode: () => false };
    registry.step(snapshot);
  };
  return { registry, step, store };
}

test("Remote ID, piste MAC et piste SDR cohérente : un seul drone", () => {
  const { registry, step } = makeRegistry();
  const identified = macTrack("m-1", DJI_MAC, DJI_UAS_ID, 100, 50);
  const link = bandTrack("k-1", "dji", 5_745_000_000, 160, 20);
  const farAway = bandTrack("k-2", "elrs", 868_000_000, 1_500, 1_500);
  step([identified, link, farAway], [announcement(DJI_UAS_ID, DJI_MAC, 110, 60, { trackId: "m-1" })]);
  const records = registry.records();
  expect(records.length).toBe(2);
  const dji = records.find((record) => record.identifiers.uasId === DJI_UAS_ID)!;
  expect(dji.trackIds.sort()).toEqual(["k-1", "m-1"]);
  expect(dji.sources.sort()).toEqual(["remoteid", "sdr"]);
  expect(dji.protocolId).toBe("dji-ocusync");
  expect(dji.position?.kind).toBe("annoncée");
  expect(dji.pilot).not.toBeNull();
  expect(dji.status).toBe("actif");
  expect(dji.verdict).toBe("cohérent");
  expect(records.find((record) => record.trackIds.includes("k-2"))!.identifiers.uasId).toBeNull();
});

test("une piste SDR de signature incompatible n'est pas rattachée", () => {
  const { registry, step } = makeRegistry();
  step([macTrack("m-1", DJI_MAC, DJI_UAS_ID, 100, 50), bandTrack("k-1", "wifi", 2_437_000_000, 120, 40)]);
  expect(registry.records().length).toBe(2);
});

test("une piste SDR vue avant l'identité est fusionnée quand le drone se déclare", () => {
  const { registry, step } = makeRegistry();
  const link = bandTrack("k-1", "dji", 5_745_000_000, 160, 20);
  step([link]);
  expect(registry.records().length).toBe(1);
  step([link, macTrack("m-1", DJI_MAC, DJI_UAS_ID, 100, 50)]);
  const records = registry.records();
  expect(records.length).toBe(1);
  expect(records[0]!.trackIds.sort()).toEqual(["k-1", "m-1"]);
  expect(records[0]!.firstSeenT).toBeLessThan(records[0]!.lastSeenT);
});

test("drone perdu, puis reconnu par son identifiant sans nouvel enregistrement", () => {
  const { registry, step } = makeRegistry();
  step([macTrack("m-1", DJI_MAC, DJI_UAS_ID, 100, 50)]);
  step([]);
  expect(registry.records()[0]!.status).toBe("perdu");
  step([macTrack("m-7", DJI_MAC, DJI_UAS_ID, 100, 50)]);
  const records = registry.records();
  expect(records.length).toBe(1);
  expect(records[0]!.status).toBe("actif");
  expect(records[0]!.trackIds).toEqual(["m-1", "m-7"]);
});

test("annonce suspecte : la position retenue est la position mesurée", () => {
  const { registry, step } = makeRegistry();
  step([macTrack("m-1", DJI_MAC, DJI_UAS_ID, 100, 50)], [announcement(DJI_UAS_ID, DJI_MAC, 500, 50, { trackId: "m-1", isSuspect: true, verdict: "suspect" })]);
  const record = registry.records()[0]!;
  expect(record.isSuspect).toBe(true);
  expect(record.verdict).toBe("suspect");
  expect(record.position?.kind).toBe("mesurée");
});

test("renommer et vider le registre", () => {
  const { registry, step } = makeRegistry();
  step([macTrack("m-1", DJI_MAC, DJI_UAS_ID, 100, 50)]);
  const droneId = registry.records()[0]!.droneId;
  expect(registry.rename(droneId, "  Mavic de l'équipe ")).toBe(true);
  step([macTrack("m-1", DJI_MAC, DJI_UAS_ID, 100, 50)]);
  expect(registry.records()[0]!.name).toBe("Mavic de l'équipe");
  expect(registry.rename("d-404", "x")).toBe(false);
  registry.clear();
  expect(registry.records()).toEqual([]);
});

test("scénario mixte-24-58 : trois drones, chacun relié à sa piste SDR, l'usurpateur suspect", () => {
  const harness = makeHarness(12);
  harness.engine.control({ action: "loadScenario", scenarioId: "mixte-24-58" });
  harness.advance(60_000);
  const drones = harness.engine.state().drones!;
  expect(drones.length).toBe(3);
  for (const drone of drones) {
    expect(drone.trackIds.some((trackId) => trackId.startsWith("k-"))).toBe(true);
    expect(drone.trackIds.some((trackId) => trackId.startsWith("m-"))).toBe(true);
    expect(drone.isSimulated).toBe(true);
  }
  expect(drones.filter((drone) => drone.isSuspect).length).toBe(1);
  expect(drones.find((drone) => drone.identifiers.ssid)?.protocolId).toBe("parrot-wifi");
}, 30_000);
