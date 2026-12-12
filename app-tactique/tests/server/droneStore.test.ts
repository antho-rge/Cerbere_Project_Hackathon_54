import { expect, test } from "bun:test";
import { appendFileSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fallbackCatalogue } from "../../src/server/catalogue/fallbackCatalogue.ts";
import { DroneRegistry } from "../../src/server/drones/droneRegistry.ts";
import { FileDroneStore, foldLines } from "../../src/server/drones/droneStore.ts";
import { EventLog } from "../../src/server/events.ts";
import type { TrackState } from "../../src/shared/protocol.ts";
import { DJI_MAC, DJI_UAS_ID, macTrack } from "./droneFixtures.ts";

function registryOn(path: string, start: number) {
  let clock = start;
  const registry = new DroneRegistry(new FileDroneStore(path), fallbackCatalogue(), new EventLog(() => clock), () => clock);
  return {
    registry,
    step(tracks: TrackState[]) {
      clock += 1_000;
      registry.step({ tracks, announced: [], isSimulatedNode: () => false });
    },
  };
}

test("le registre est gardé sur disque et rechargé au démarrage", () => {
  const path = join(mkdtempSync(join(tmpdir(), "registre-")), "registre.jsonl");
  const first = registryOn(path, 1_000_000);
  first.step([macTrack("m-1", DJI_MAC, DJI_UAS_ID, 100, 50)]);
  first.registry.rename("d-1", "Mavic équipe");
  first.step([macTrack("m-1", DJI_MAC, DJI_UAS_ID, 100, 50)]);
  const linesAfterTwoSteps = readFileSync(path, "utf8").trim().split("\n").length;
  first.step([macTrack("m-1", DJI_MAC, DJI_UAS_ID, 100, 50)]);
  expect(readFileSync(path, "utf8").trim().split("\n").length).toBe(linesAfterTwoSteps);

  const second = registryOn(path, 2_000_000);
  const reloaded = second.registry.records();
  expect(reloaded.length).toBe(1);
  expect(reloaded[0]!.droneId).toBe("d-1");
  expect(reloaded[0]!.status).toBe("perdu");
  expect(reloaded[0]!.name).toBe("Mavic équipe");
  expect(reloaded[0]!.trackIds).toEqual([]);
  expect(reloaded[0]!.protocolId).toBe("dji-ocusync");
  expect(readFileSync(path, "utf8").trim().split("\n").length).toBe(1);

  second.step([macTrack("m-1", DJI_MAC, DJI_UAS_ID, 100, 50)]);
  second.step([macTrack("m-2", "90:03:b7:00:00:09", null, 900, 900, { source: "wifi-ap", signature: "wifi", uasId: null, label: "Anafi" })]);
  const records = second.registry.records();
  expect(records.map((record) => record.droneId).sort()).toEqual(["d-1", "d-2"]);
  expect(records.find((record) => record.droneId === "d-1")!.name).toBe("Mavic équipe");

  second.registry.clear();
  expect(readFileSync(path, "utf8")).toBe("");
  expect(registryOn(path, 3_000_000).registry.records()).toEqual([]);
});

test("une ligne abîmée du fichier est ignorée", () => {
  const path = join(mkdtempSync(join(tmpdir(), "registre-")), "registre.jsonl");
  const writer = registryOn(path, 1_000_000);
  writer.step([macTrack("m-1", DJI_MAC, DJI_UAS_ID, 100, 50)]);
  appendFileSync(path, "{pas du json\n{\"kind\":\"drone\"}\n");
  expect(foldLines(readFileSync(path, "utf8")).length).toBe(1);
  expect(registryOn(path, 2_000_000).registry.records().length).toBe(1);
});
