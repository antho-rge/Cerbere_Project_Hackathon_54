import { expect, test } from "bun:test";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fallbackCatalogue } from "../../src/server/catalogue/fallbackCatalogue.ts";
import { DroneRegistry } from "../../src/server/drones/droneRegistry.ts";
import { FileDroneStore, MemoryDroneStore, type DroneStore } from "../../src/server/drones/droneStore.ts";
import { EventLog } from "../../src/server/events.ts";
import type { DetectionMessage, RemoteIdMessage, TrackState } from "../../src/shared/protocol.ts";
import { macTrack } from "./droneFixtures.ts";
import { WIFI_CAPS, makeHarness, offset } from "./harness.ts";

const SERIAL = "1581F5FJD239C00DW22E";
const HOTSPOT = "ESSAI54-FAUX-DRONE";
const FIRST_RANDOM_MAC = "8e:bf:ea:8f:8e:3c";
const SECOND_RANDOM_MAC = "8e:bf:ea:8f:90:98";

function accessPoint(nodeId: string, t: number, mac: string, ssid: string, extra: Partial<DetectionMessage> = {}): DetectionMessage {
  return { type: "detection", nodeId, t, freqHz: 2_437_000_000, bwHz: 20_000_000, rssiDb: -60, snrDb: 35, signature: "wifi", confidence: 0.6, source: "wifi-ap", mac, ssid, ...extra };
}

function remoteId(nodeId: string, t: number, extra: Partial<RemoteIdMessage> = {}): RemoteIdMessage {
  return { type: "remoteid", nodeId, t, transport: "ble4", rssiDb: -70, mac: "60:60:1f:12:34:56", uasId: SERIAL, drone: { ...offset(100, 50) }, ...extra };
}

function phoneHarness() {
  const harness = makeHarness();
  const phone = harness.join("tel-1", { name: "Téléphone", kind: "phone", caps: WIFI_CAPS, agentClass: "phone-wifi" }, offset(0, 0));
  return { harness, phone };
}

function registryWith(store: DroneStore, origins: Map<string, boolean>) {
  let clock = 1_765_500_000_000;
  const registry = new DroneRegistry(store, fallbackCatalogue(), new EventLog(() => clock), () => clock);
  const step = (tracks: TrackState[]) => {
    clock += 1_000;
    registry.step({ tracks, announced: [], isSimulatedNode: (nodeId) => origins.get(nodeId) ?? null });
  };
  return { registry, step };
}

test("annonce Remote ID : constructeur et modèle tirés du numéro de série", () => {
  const { harness, phone } = phoneHarness();
  phone.send(remoteId("tel-1", harness.now()));
  harness.advance(1_100);
  const state = harness.engine.state();
  const announced = state.announced![0]!;
  expect(announced.vendor).toBe("DJI");
  expect(announced.model).toBe("M3T");
  const track = state.tracks.find((candidate) => candidate.uasId === SERIAL)!;
  expect(track.label).toBe("DJI M3T");
  const record = state.drones!.find((drone) => drone.identifiers.uasId === SERIAL)!;
  expect(record.vendor).toBe("DJI");
  expect(record.model).toBe("M3T");
  expect(record.name.startsWith("DJI M3T")).toBe(true);
});

test("annonce Remote ID : un numéro inconnu des bases ne donne ni constructeur ni modèle", () => {
  const { harness, phone } = phoneHarness();
  phone.send(remoteId("tel-1", harness.now(), { uasId: "ZZZZ0001", mac: "02:00:00:00:00:01" }));
  harness.advance(1_100);
  const announced = harness.engine.state().announced![0]!;
  expect(announced.vendor).toBeNull();
  expect(announced.model).toBeNull();
});

test("annonce Remote ID : ce que l'agent a fourni garde la priorité sur les bases", () => {
  const { harness, phone } = phoneHarness();
  phone.send(accessPoint("tel-1", harness.now(), "60:60:1f:12:34:56", "", { source: "remoteid", uasId: SERIAL, vendor: "DJI", model: "Mini 4 Pro", ssid: null }));
  phone.send(remoteId("tel-1", harness.now()));
  harness.advance(1_100);
  const announced = harness.engine.state().announced![0]!;
  expect(announced.vendor).toBe("DJI");
  expect(announced.model).toBe("Mini 4 Pro");
});

test("point d'accès : constructeur et modèle complétés par la règle du nom de réseau, puis par le préfixe MAC", () => {
  const { harness, phone } = phoneHarness();
  phone.send(accessPoint("tel-1", harness.now(), "60:60:1f:00:00:01", "Mavic_Air_1234", { vendor: "inconnu", model: "inconnu" }));
  phone.send(accessPoint("tel-1", harness.now(), "60:60:1f:00:00:02", "MaisonBox"));
  harness.advance(1_100);
  const tracks = harness.engine.state().tracks;
  const mavic = tracks.find((track) => track.ssid === "Mavic_Air_1234")!;
  expect([mavic.vendor, mavic.model]).toEqual(["DJI", "Mavic"]);
  expect(mavic.label).toBe("Mavic_Air_1234");
  const other = tracks.find((track) => track.ssid === "MaisonBox")!;
  expect([other.vendor, other.model]).toEqual(["DJI", null]);
  const record = harness.engine.state().drones!.find((drone) => drone.identifiers.ssid === "Mavic_Air_1234")!;
  expect([record.vendor, record.model]).toEqual(["DJI", "Mavic"]);
});

test("point d'accès : le constructeur fourni par l'agent n'est pas remplacé", () => {
  const { harness, phone } = phoneHarness();
  phone.send(accessPoint("tel-1", harness.now(), "90:03:b7:00:00:01", "ANAFI-123", { vendor: "Parrot", model: "Anafi" }));
  harness.advance(1_100);
  const track = harness.engine.state().tracks[0]!;
  expect([track.vendor, track.model, track.label]).toEqual(["Parrot", "Anafi", "Anafi"]);
});

test("même nom de réseau, adresses aléatoires différentes : une seule piste et une seule fiche", () => {
  const { harness, phone } = phoneHarness();
  phone.send(accessPoint("tel-1", harness.now(), FIRST_RANDOM_MAC, HOTSPOT));
  harness.advance(1_100);
  phone.send(accessPoint("tel-1", harness.now(), SECOND_RANDOM_MAC, HOTSPOT));
  harness.advance(1_100);
  const state = harness.engine.state();
  const tracks = state.tracks.filter((track) => track.ssid === HOTSPOT);
  expect(tracks.length).toBe(1);
  expect(tracks[0]!.mac).toBe(SECOND_RANDOM_MAC);
  const drones = state.drones!.filter((drone) => drone.identifiers.ssid === HOTSPOT);
  expect(drones.length).toBe(1);
  expect(drones[0]!.identifiers.mac).toBe(SECOND_RANDOM_MAC);
  expect(drones[0]!.macs).toEqual([FIRST_RANDOM_MAC, SECOND_RANDOM_MAC]);
});

test("même nom de réseau, deux adresses universelles : deux drones", () => {
  const { harness, phone } = phoneHarness();
  phone.send(accessPoint("tel-1", harness.now(), "60:60:1f:00:00:01", "TELLO-AAAA"));
  phone.send(accessPoint("tel-1", harness.now(), "60:60:1f:00:00:02", "TELLO-AAAA"));
  harness.advance(1_100);
  const state = harness.engine.state();
  expect(state.tracks.filter((track) => track.ssid === "TELLO-AAAA").length).toBe(2);
  expect(state.drones!.filter((drone) => drone.identifiers.ssid === "TELLO-AAAA").length).toBe(2);
});

test("adresse aléatoire et adresse universelle au même nom : deux drones", () => {
  const { harness, phone } = phoneHarness();
  phone.send(accessPoint("tel-1", harness.now(), "60:60:1f:00:00:01", HOTSPOT));
  phone.send(accessPoint("tel-1", harness.now(), FIRST_RANDOM_MAC, HOTSPOT));
  harness.advance(1_100);
  expect(harness.engine.state().drones!.filter((drone) => drone.identifiers.ssid === HOTSPOT).length).toBe(2);
});

test("registre : une fiche perdue est retrouvée par son nom de réseau quand l'adresse aléatoire a changé, même après redémarrage", () => {
  const path = join(mkdtempSync(join(tmpdir(), "registre-")), "registre.jsonl");
  const origins = new Map([["tel-1", false]]);
  const wifi = { source: "wifi-ap" as const, signature: "wifi" as const, uasId: null, ssid: HOTSPOT, label: HOTSPOT };
  const first = registryWith(new FileDroneStore(path), origins);
  first.step([macTrack("m-1", FIRST_RANDOM_MAC, null, 100, 50, wifi)]);
  const second = registryWith(new FileDroneStore(path), origins);
  second.step([macTrack("m-1", SECOND_RANDOM_MAC, null, 100, 50, wifi)]);
  const records = second.registry.records();
  expect(records.length).toBe(1);
  expect(records[0]!.droneId).toBe("d-1");
  expect(records[0]!.identifiers.mac).toBe(SECOND_RANDOM_MAC);
  expect(records[0]!.macs).toEqual([FIRST_RANDOM_MAC, SECOND_RANDOM_MAC]);
});

test("registre : les anciennes lignes, sans constructeur ni adresses vues, se relisent", () => {
  const path = join(mkdtempSync(join(tmpdir(), "registre-")), "registre.jsonl");
  const legacy = {
    kind: "drone",
    t: 1797068920963,
    drone: {
      record: {
        droneId: "d-6",
        firstSeenT: 1797068920963,
        lastSeenT: 1797068930963,
        status: "actif",
        name: HOTSPOT,
        protocolId: "inconnu",
        confidence: 0.35,
        identifiers: { uasId: null, mac: SECOND_RANDOM_MAC, ssid: HOTSPOT },
        sources: ["wifi-ap"],
        seenBy: ["tel-1"],
        trackIds: ["m-6"],
        announcedId: null,
        position: null,
        pilot: null,
        isSuspect: false,
        weaknessCount: 0,
      },
      customName: null,
      evidence: { macs: [SECOND_RANDOM_MAC], ssids: [HOTSPOT], labels: [], uasIds: [], transports: [], signatures: ["wifi"], freqsHz: [2437000000] },
    },
  };
  writeFileSync(path, `${JSON.stringify(legacy)}\n`);
  const { registry, step } = registryWith(new FileDroneStore(path), new Map([["tel-1", false]]));
  expect(registry.records()[0]!.droneId).toBe("d-6");
  step([macTrack("m-1", "8e:bf:ea:8f:aa:01", null, 100, 50, { source: "wifi-ap", signature: "wifi", uasId: null, ssid: HOTSPOT, label: HOTSPOT })]);
  const records = registry.records();
  expect(records.length).toBe(1);
  expect(records[0]!.macs).toEqual([SECOND_RANDOM_MAC, "8e:bf:ea:8f:aa:01"]);
  expect(records[0]!.vendor).toBeNull();
});

test("une fiche vue seulement par des agents simulés reste simulée quand ces agents ont quitté le registre des nœuds", () => {
  const origins = new Map([
    ["sim-8", true],
    ["sim-9", true],
  ]);
  const { registry, step } = registryWith(new MemoryDroneStore(), origins);
  const track = macTrack("m-1", "60:60:1f:00:00:01", null, 100, 50, { detectedBy: ["sim-8"], confirmedBy: ["sim-8"] });
  step([track]);
  expect(registry.records()[0]!.isSimulated).toBe(true);
  origins.delete("sim-8");
  step([{ ...track, detectedBy: ["sim-8", "sim-9"], confirmedBy: ["sim-9"] }]);
  expect(registry.records()[0]!.isSimulated).toBe(true);
  step([{ ...track, status: "lost" }]);
  expect(registry.records()[0]!.isSimulated).toBe(true);
});

test("une fiche vue aussi par un agent réel n'est pas simulée, même après son départ", () => {
  const origins = new Map([
    ["sim-1", true],
    ["tel-1", false],
  ]);
  const { registry, step } = registryWith(new MemoryDroneStore(), origins);
  const track = macTrack("m-1", "60:60:1f:00:00:01", null, 100, 50, { detectedBy: ["sim-1"], confirmedBy: ["sim-1"] });
  step([track]);
  expect(registry.records()[0]!.isSimulated).toBe(true);
  step([{ ...track, detectedBy: ["sim-1", "tel-1"] }]);
  expect(registry.records()[0]!.isSimulated).toBe(false);
  origins.delete("tel-1");
  step([track]);
  expect(registry.records()[0]!.isSimulated).toBe(false);
});

test("moteur : une fiche d'agents simulés reste simulée quand la simulation retire ces agents, pistes encore vivantes", () => {
  const harness = makeHarness();
  const link = { linkId: "link-sim-8", origin: "sim" as const, send: () => undefined };
  harness.engine.receive(link, { type: "hello", nodeId: "sim-8", name: "Agent simulé", kind: "phone", caps: WIFI_CAPS });
  harness.engine.receive(link, { type: "pose", nodeId: "sim-8", t: harness.now(), ...offset(0, 0), accM: 4 });
  harness.engine.receive(link, accessPoint("sim-8", harness.now(), "60:60:1f:00:00:01", "TELLO-AAAA"));
  harness.advance(1_100);
  expect(harness.engine.state().drones![0]!.isSimulated).toBe(true);
  harness.engine.registry.remove("sim-8");
  harness.advance(1_100);
  const record = harness.engine.state().drones![0]!;
  expect(record.status).toBe("actif");
  expect(record.isSimulated).toBe(true);
});
