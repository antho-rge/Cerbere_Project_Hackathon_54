import { describe, expect, test } from "bun:test";
import type { DroneRecord } from "../../src/shared/protocol.ts";
import { filterDrones, identifierList, registryView, sessionSpan, sortDrones, sourceTags, spanFractions } from "../../src/client/state/droneRegistry.ts";

function drone(patch: Partial<DroneRecord> & { droneId: string }): DroneRecord {
  return {
    firstSeenT: 1_000,
    lastSeenT: 2_000,
    status: "actif",
    name: patch.droneId,
    protocolId: null,
    confidence: 0.5,
    identifiers: { uasId: null, mac: null, ssid: null },
    sources: ["sdr"],
    seenBy: [],
    trackIds: [],
    announcedId: null,
    position: null,
    pilot: null,
    isSuspect: false,
    weaknessCount: 0,
    ...patch,
  };
}

const fleet = [
  drone({ droneId: "d-1", name: "Tello", firstSeenT: 100, lastSeenT: 900, status: "perdu", identifiers: { uasId: null, mac: "60:60:1f:5a:21:c3", ssid: "TELLO-5A21C3" }, sources: ["wifi-ap"] }),
  drone({ droneId: "d-2", name: "DJI Mini 3", firstSeenT: 300, lastSeenT: 5_000, isSuspect: true, identifiers: { uasId: "1581F5FJD239400CS0XY", mac: null, ssid: null }, sources: ["remoteid", "sdr"] }),
  drone({ droneId: "d-3", name: "anafi", firstSeenT: 600, lastSeenT: 4_000, protocolId: "parrot-anafi", sources: ["wifi-ap", "wifi-frame"] }),
];

const ids = (list: DroneRecord[]) => list.map((item) => item.droneId);

describe("registre des drones", () => {
  test("tri par défaut : dernière vue, du plus récent au plus ancien", () => {
    expect(ids(sortDrones(fleet, "derniere"))).toEqual(["d-2", "d-3", "d-1"]);
  });

  test("tri par première vue, du plus récent au plus ancien", () => {
    expect(ids(sortDrones(fleet, "premiere"))).toEqual(["d-3", "d-2", "d-1"]);
  });

  test("tri par nom, sans tenir compte de la casse", () => {
    expect(ids(sortDrones(fleet, "nom"))).toEqual(["d-3", "d-2", "d-1"]);
  });

  test("tri par état : actifs d'abord, suspects en tête", () => {
    expect(ids(sortDrones(fleet, "etat"))).toEqual(["d-2", "d-3", "d-1"]);
  });

  test("le tri ne modifie pas la liste reçue", () => {
    const before = ids(fleet);
    sortDrones(fleet, "nom");
    expect(ids(fleet)).toEqual(before);
  });

  test("filtre texte sur nom, MAC, SSID, n° de série et protocole", () => {
    const empty = { isActiveOnly: false, isSuspectOnly: false };
    expect(ids(filterDrones(fleet, { ...empty, text: "tello" }))).toEqual(["d-1"]);
    expect(ids(filterDrones(fleet, { ...empty, text: "5a:21" }))).toEqual(["d-1"]);
    expect(ids(filterDrones(fleet, { ...empty, text: "1581F5" }))).toEqual(["d-2"]);
    expect(ids(filterDrones(fleet, { ...empty, text: "parrot" }))).toEqual(["d-3"]);
    expect(ids(filterDrones(fleet, { ...empty, text: "dji mini" }))).toEqual(["d-2"]);
  });

  test("filtres actifs seulement et suspects seulement", () => {
    expect(ids(filterDrones(fleet, { text: "", isActiveOnly: true, isSuspectOnly: false }))).toEqual(["d-2", "d-3"]);
    expect(ids(filterDrones(fleet, { text: "", isActiveOnly: false, isSuspectOnly: true }))).toEqual(["d-2"]);
  });

  test("vue du registre : filtre puis tri", () => {
    expect(ids(registryView(fleet, "nom", { text: "", isActiveOnly: true, isSuspectOnly: false }))).toEqual(["d-3", "d-2"]);
  });

  test("sources regroupées et identifiants présents seulement", () => {
    expect(sourceTags(fleet[2]!)).toEqual(["Wi-Fi"]);
    expect(identifierList(fleet[0]!).map((item) => item.label)).toEqual(["MAC", "SSID"]);
  });

  test("bande de temps bornée à la session", () => {
    const span = sessionSpan(fleet, 6_000)!;
    expect(span.startT).toBe(100);
    const bar = spanFractions(fleet[0]!, span);
    expect(bar.left).toBe(0);
    expect(bar.width).toBeGreaterThan(0);
    expect(bar.left + bar.width).toBeLessThanOrEqual(1);
    expect(sessionSpan([], 0)).toBeNull();
  });
});

test("la recherche du registre trouve un drone par son constructeur ou son modèle", () => {
  const drones = [drone({ droneId: "d-1", vendor: "DJI", model: "M3T" }), drone({ droneId: "d-2" })];
  expect(filterDrones(drones, { text: "m3t", isActiveOnly: false, isSuspectOnly: false }).map((item) => item.droneId)).toEqual(["d-1"]);
  expect(filterDrones(drones, { text: "dji", isActiveOnly: false, isSuspectOnly: false }).map((item) => item.droneId)).toEqual(["d-1"]);
});
