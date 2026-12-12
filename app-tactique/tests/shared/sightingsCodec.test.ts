import { expect, test } from "bun:test";
import { decodeClientMessage } from "../../src/shared/codec.ts";
import type { SightingsMessage } from "../../src/shared/protocol.ts";

const PROTOCOL_EXAMPLE = {
  type: "sightings",
  nodeId: "t-4202",
  t: 1797090000000,
  wifi: [
    { mac: "d8:3a:dd:e2:4f:1b", ssid: "drone-pi-sensors", freqHz: 2437000000, bwHz: 20000000, rssiDb: -61, security: "WPA2", isDrone: true },
    { mac: "8e:bf:ea:8f:90:98", ssid: null, freqHz: 5180000000, bwHz: 80000000, rssiDb: -78, security: "WPA3" },
  ],
  ble: [{ mac: "4a:11:22:33:44:55", name: null, rssiDb: -70, count: 12, serviceUuids: ["fffa"], manufacturerIds: [2250], isRemoteId: true, isLongRange: false }],
};

function decodeSightings(value: unknown): SightingsMessage {
  const decoded = decodeClientMessage(JSON.stringify(value));
  if (!decoded.ok) throw new Error(decoded.reason);
  if (decoded.message.type !== "sightings") throw new Error("type inattendu");
  return decoded.message;
}

test("l'exemple du protocole est accepté tel quel", () => {
  const message = decodeSightings(PROTOCOL_EXAMPLE);
  expect(message.wifi).toHaveLength(2);
  expect(message.wifi![0]).toMatchObject({ mac: "d8:3a:dd:e2:4f:1b", ssid: "drone-pi-sensors", isDrone: true, security: "WPA2" });
  expect(message.wifi![1]!.ssid).toBeNull();
  expect(message.ble![0]).toMatchObject({ mac: "4a:11:22:33:44:55", count: 12, serviceUuids: ["fffa"], manufacturerIds: [2250], isRemoteId: true });
});

test("listes absentes ou d'un autre type : message gardé, listes vides", () => {
  expect(decodeSightings({ type: "sightings", nodeId: "n", t: 1 })).toEqual({ type: "sightings", nodeId: "n", t: 1, wifi: [], ble: [] });
  expect(decodeSightings({ type: "sightings", nodeId: "n", t: 1, wifi: "x", ble: { a: 1 } }).wifi).toEqual([]);
});

test("entrées mal formées écartées une à une", () => {
  const message = decodeSightings({
    type: "sightings",
    nodeId: "n",
    t: 1,
    wifi: [
      null,
      "texte",
      { ssid: "sans adresse", freqHz: 2412e6, rssiDb: -50 },
      { mac: "aa:bb:cc:dd:ee:01", ssid: "sans niveau", freqHz: 2412e6 },
      { mac: "aa:bb:cc:dd:ee:02", ssid: "sans fréquence", rssiDb: -40 },
      { mac: "AA:BB:CC:DD:EE:03", ssid: "", freqHz: 2412e6, rssiDb: -40, bwHz: "20", security: 7, isDrone: "oui" },
    ],
    ble: [{ mac: "", rssiDb: -50 }, { mac: "11:22:33:44:55:66", rssiDb: "-50" }, { mac: "11:22:33:44:55:67", rssiDb: -50, count: -3, serviceUuids: ["180F", 3, null], manufacturerIds: [76, 70000, 1.5, "6"] }],
  });
  expect(message.wifi).toEqual([{ mac: "aa:bb:cc:dd:ee:03", ssid: null, freqHz: 2412e6, rssiDb: -40, security: null, isDrone: false }]);
  expect(message.ble).toEqual([
    { mac: "11:22:33:44:55:67", name: null, rssiDb: -50, count: 1, serviceUuids: ["180f"], manufacturerIds: [76], isRemoteId: false, isLongRange: false },
  ]);
});

test("au plus 200 entrées par liste, chaînes bornées et sans caractères de contrôle", () => {
  const wifi = Array.from({ length: 260 }, (_, index) => ({ mac: `02:00:00:00:${String(Math.floor(index / 100)).padStart(2, "0")}:${String(index % 100).padStart(2, "0")}`, ssid: "x".repeat(300), freqHz: 2412e6, rssiDb: -60 }));
  const message = decodeSightings({ type: "sightings", nodeId: "n", t: 1, wifi, ble: [{ mac: "m".repeat(65), rssiDb: -1 }, { mac: "b1", name: "nom\u0000\nmontre", rssiDb: -1 }] });
  expect(message.wifi).toHaveLength(200);
  expect(message.wifi![0]!.ssid).toHaveLength(64);
  expect(message.ble).toHaveLength(1);
  expect(message.ble![0]!.name).toBe("nommontre");
});

test("nodeId et t restent obligatoires", () => {
  const decoded = decodeClientMessage(JSON.stringify({ type: "sightings", t: 1, wifi: [] }));
  expect(decoded).toEqual({ ok: false, reason: "sightings.nodeId" });
  expect(decodeClientMessage(JSON.stringify({ type: "sightings", nodeId: "n" }))).toEqual({ ok: false, reason: "sightings.t" });
});
