import { expect, test } from "bun:test";
import type { RemoteIdMessage } from "../../src/shared/protocol.ts";
import { WIFI_CAPS, makeHarness, offset } from "./harness.ts";

function remoteId(nodeId: string, t: number, fields: Partial<RemoteIdMessage>): RemoteIdMessage {
  return { type: "remoteid", nodeId, t, transport: "ble4", rssiDb: -70, mac: "60:60:1f:aa:bb:01", uasId: "1581F5FJD239C00DW22E", ...fields };
}

test("Remote ID : agrégé par uasId, vu par plusieurs nœuds, traîne, journal à la première annonce, expiration après 30 s", () => {
  const harness = makeHarness();
  const alpha = harness.join("tel-a", { name: "Alpha", kind: "phone", caps: WIFI_CAPS }, offset(-200, 0));
  const bravo = harness.join("pc-b", { name: "Bravo", kind: "sdr", caps: WIFI_CAPS }, offset(200, 0));
  for (let second = 0; second < 6; second += 1) {
    const drone = offset(10 * second, 50);
    expect(alpha.send(remoteId("tel-a", harness.now(), { rssiDb: -72, drone: { lat: drone.lat, lon: drone.lon, heightM: 50 }, pilot: { lat: 48.71, lon: 6.2 } }))).toBe(true);
    expect(bravo.send(remoteId("pc-b", harness.now(), { transport: "wifi-beacon", mac: "60:60:1f:aa:bb:02", rssiDb: -80, drone: { lat: drone.lat, lon: drone.lon } }))).toBe(true);
    harness.advance(1_000);
  }
  const announced = harness.engine.state().announced!;
  expect(announced.length).toBe(1);
  const drone = announced[0]!;
  expect(drone.uasId).toBe("1581F5FJD239C00DW22E");
  expect(drone.transports.sort()).toEqual(["ble4", "wifi-beacon"]);
  expect(drone.seenBy.map((sighting) => sighting.nodeId)).toEqual(["tel-a", "pc-b"]);
  expect(drone.seenBy[0]!.rssiDb).toBe(-72);
  expect(drone.pilot).toEqual({ lat: 48.71, lon: 6.2, source: null });
  expect(drone.drone?.heightM).toBeNull();
  expect(drone.trail.length).toBe(6);
  expect(drone.trackId).not.toBeNull();
  const firstAnnouncements = harness.engine.events.recent().filter((entry) => entry.text.includes("drone qui s'annonce"));
  expect(firstAnnouncements.length).toBe(1);
  harness.advance(31_000);
  expect(harness.engine.state().announced!.length).toBe(0);
  expect(harness.engine.events.recent().some((entry) => entry.text.includes("silencieux depuis 30 s"))).toBe(true);
});

test("Remote ID sans numéro de série : clé par adresse MAC, position nulle ignorée", () => {
  const harness = makeHarness();
  const node = harness.join("pc-1", { name: "PC", kind: "sdr", caps: WIFI_CAPS }, offset(0, 0));
  node.send(remoteId("pc-1", harness.now(), { uasId: null, mac: "AA:BB:CC:DD:EE:FF", drone: { lat: 0, lon: 0 } }));
  harness.advance(1_100);
  const announced = harness.engine.state().announced!;
  expect(announced.length).toBe(1);
  expect(announced[0]!.uasId).toBe("aa:bb:cc:dd:ee:ff");
  expect(announced[0]!.drone).toBeNull();
  expect(announced[0]!.gapM).toBeNull();
});
