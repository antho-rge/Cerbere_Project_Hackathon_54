import { describe, expect, test } from "bun:test";
import {
  countText,
  detailText,
  droneText,
  emitterTitle,
  emptyText,
  focusTarget,
  formatBytes,
  heardByText,
  listeningPath,
  radioText,
  summaryText,
  vendorText,
} from "../../src/client/state/listening.ts";
import { navigationFrom } from "../../src/client/state/navigation.ts";
import { emitterQueryFrom, wifiChannel, type HeardEmitter } from "../../src/shared/observations.ts";

function emitter(patch: Partial<HeardEmitter> = {}): HeardEmitter {
  return {
    kind: "wifi",
    mac: "d8:3a:dd:e2:4f:1b",
    name: "drone-pi-sensors",
    vendor: null,
    model: null,
    isRandomMac: false,
    isDrone: false,
    droneReason: null,
    freqHz: 2437e6,
    bwHz: 20e6,
    security: "WPA2",
    serviceUuids: [],
    manufacturerIds: [],
    isLongRange: false,
    firstSeenT: 1,
    lastSeenT: 2,
    count: 3,
    advertCount: 3,
    lastRssiDb: -70,
    bestRssiDb: -61,
    bestAt: null,
    heardBy: [{ nodeId: "p-1", name: "Alpha" }],
    ...patch,
  };
}

describe("vue Écoute", () => {
  test("onglet de premier niveau dans l'adresse", () => {
    expect(navigationFrom(new URLSearchParams("onglet=ecoute")).sheet).toBe("ecoute");
  });

  test("filtres traduits en requête, relue par le serveur", () => {
    expect(listeningPath("/api/observations", "tout", "", 500)).toBe("/api/observations?limit=500");
    expect(listeningPath("/api/observations", "drones", " dji ", 500)).toBe("/api/observations?drones=1&q=dji&limit=500");
    const query = emitterQueryFrom(new URL(`http://h${listeningPath("/api/observations", "ble", "montre", 50)}`).searchParams);
    expect(query).toEqual({ kind: "ble", isDroneOnly: false, text: "montre", limit: 50, sort: "derniere" });
    expect(emitterQueryFrom(new URLSearchParams("limit=999999&type=zigbee&tri=nimporte"))).toEqual({ kind: null, isDroneOnly: false, text: "", limit: 5000, sort: "derniere" });
  });

  test("résumé en une ligne", () => {
    const summary = { wifi: 12, ble: 1, drones: 1, total: 13, journal: { day: "2026-12-12", file: "f", bytes: 1_572_864, maxBytes: 1, isFull: false } };
    expect(summaryText(summary)).toBe("12 réseaux Wi-Fi, 1 émetteur Bluetooth, 1 reconnu comme drone, journal du jour 1,5 Mo");
    expect(summaryText({ ...summary, drones: 0, journal: { ...summary.journal, bytes: 900, isFull: true } })).toContain("0 reconnu comme drone, journal du jour 900 o, plein");
    expect(formatBytes(4096)).toBe("4 ko");
  });

  test("libellés d'un émetteur Wi-Fi", () => {
    expect(emitterTitle(emitter({ name: null }))).toBe("réseau masqué");
    expect(radioText(emitter())).toBe("canal 6, 2,437 GHz, 20 MHz");
    expect(radioText(emitter({ freqHz: 5180e6, bwHz: null }))).toBe("canal 36, 5,180 GHz");
    expect(detailText(emitter({ security: null }))).toBe("sécurité inconnue");
    expect(vendorText(emitter({ vendor: "DJI", model: "Tello" }))).toBe("DJI Tello");
    expect(droneText(emitter({ isDrone: true, droneReason: "reseau" }))).toBe("drone, nom de réseau connu");
    expect(droneText(emitter())).toBeNull();
    expect(countText(emitter())).toBe("3 écoutes");
    expect(heardByText(emitter({ heardBy: [{ nodeId: "p-1", name: "Alpha" }, { nodeId: "p-2", name: "" }] }))).toBe("Alpha, p-2");
  });

  test("libellés d'un émetteur Bluetooth", () => {
    const ble = emitter({ kind: "ble", name: null, freqHz: null, bwHz: null, security: null, serviceUuids: ["fffa"], manufacturerIds: [2250], advertCount: 40, isLongRange: true });
    expect(emitterTitle(ble)).toBe("sans nom");
    expect(radioText(ble)).toBe("Bluetooth longue portée");
    expect(detailText(ble)).toBe("services fffa, sociétés 0x08CA");
    expect(detailText({ ...ble, serviceUuids: [], manufacturerIds: [] })).toBe("aucun service annoncé");
    expect(countText(ble)).toBe("3 écoutes, 40 annonces");
  });

  test("centrage seulement avec une position d'observateur", () => {
    expect(focusTarget(emitter())).toBeNull();
    expect(focusTarget(emitter({ bestAt: { nodeId: "p-1", lat: 48.7, lon: 6.2, accM: 4, t: 1 } }))).toEqual({ lat: 48.7, lon: 6.2 });
  });

  test("canaux Wi-Fi", () => {
    expect([2412e6, 2484e6, 5745e6, 5975e6, 2413e6, 900e6].map(wifiChannel)).toEqual([1, 14, 149, 5, null, null]);
  });

  test("message quand la liste est vide", () => {
    expect(emptyText("tout", "", 0)).toContain("Rien d'entendu");
    expect(emptyText("tout", "xyz", 4)).toBe("Aucun émetteur ne correspond à « xyz ».");
    expect(emptyText("drones", "", 4)).toBe("Aucun émetteur reconnu comme drone.");
  });
});
