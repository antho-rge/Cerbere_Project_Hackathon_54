import { describe, expect, test } from "bun:test";
import { EmitterIndex, type Observer } from "../../src/server/observations/emitterIndex.ts";
import type { SightingsMessage } from "../../src/shared/protocol.ts";
import { emitterQueryFrom } from "../../src/shared/observations.ts";

const START = 1_797_090_000_000;

function observer(nodeId: string, at: number, pose: Observer["pose"] = { lat: 48.7, lon: 6.2, accM: 5 }): Observer {
  return { nodeId, name: `Agent ${nodeId}`, pose, receivedAt: at };
}

function scan(wifi: SightingsMessage["wifi"], ble: SightingsMessage["ble"] = []): SightingsMessage {
  return { type: "sightings", nodeId: "x", t: 0, wifi, ble };
}

const ALL = emitterQueryFrom(new URLSearchParams());

describe("index des émetteurs entendus", () => {
  test("regroupe par type et adresse, garde premier, dernier, compte et niveaux", () => {
    const index = new EmitterIndex();
    index.add(scan([{ mac: "aa:aa:aa:00:00:01", ssid: "Box", freqHz: 2437e6, rssiDb: -70, security: "WPA2" }]), observer("p-1", START, { lat: 1, lon: 1, accM: 3 }));
    index.add(scan([{ mac: "AA:AA:AA:00:00:01", ssid: "Box", freqHz: 2437e6, rssiDb: -50 }]), observer("p-2", START + 5_000, { lat: 2, lon: 2, accM: 8 }));
    index.add(scan([{ mac: "aa:aa:aa:00:00:01", ssid: "Box", freqHz: 2437e6, rssiDb: -80 }]), observer("p-1", START + 9_000, { lat: 3, lon: 3 }));
    index.add(scan([], [{ mac: "aa:aa:aa:00:00:01", name: "Montre", rssiDb: -60, count: 7, serviceUuids: ["180d"], manufacturerIds: [76] }]), observer("p-1", START + 9_000));
    const wifi = index.get("wifi", "aa:aa:aa:00:00:01")!;
    expect(index.size).toBe(2);
    expect(wifi).toMatchObject({ name: "Box", firstSeenT: START, lastSeenT: START + 9_000, count: 3, lastRssiDb: -80, bestRssiDb: -50, security: "WPA2" });
    expect(wifi.bestAt).toEqual({ nodeId: "p-2", lat: 2, lon: 2, accM: 8, t: START + 5_000 });
    expect(wifi.heardBy.map((item) => item.nodeId)).toEqual(["p-1", "p-2"]);
    const ble = index.get("ble", "aa:aa:aa:00:00:01")!;
    expect(ble).toMatchObject({ name: "Montre", count: 1, advertCount: 7, serviceUuids: ["180d"], manufacturerIds: [76] });
    expect(index.counts()).toEqual({ wifi: 1, ble: 1, drones: 0 });
  });

  test("niveau le plus fort sans position connue : pas de position inventée", () => {
    const index = new EmitterIndex();
    index.add(scan([{ mac: "aa:aa:aa:00:00:09", ssid: null, freqHz: 5180e6, rssiDb: -40 }]), observer("p-1", START, null));
    expect(index.get("wifi", "aa:aa:aa:00:00:09")!.bestAt).toBeNull();
    index.add(scan([{ mac: "aa:aa:aa:00:00:09", ssid: null, freqHz: 5180e6, rssiDb: -40 }]), observer("p-1", START + 1, { lat: 5, lon: 6 }));
    expect(index.get("wifi", "aa:aa:aa:00:00:09")!.bestAt).toMatchObject({ lat: 5, lon: 6 });
  });

  test("drapeaux drone : agent, Remote ID, nom de réseau, préfixe MAC ; constructeur déduit", () => {
    const index = new EmitterIndex();
    index.add(
      scan(
        [
          { mac: "d8:3a:dd:e2:4f:1b", ssid: "drone-pi-sensors", freqHz: 2437e6, rssiDb: -61, isDrone: true },
          { mac: "02:11:22:33:44:55", ssid: "TELLO-AB12CD", freqHz: 2412e6, rssiDb: -55 },
          { mac: "60:60:1f:00:00:01", ssid: "chez-moi", freqHz: 2412e6, rssiDb: -65 },
          { mac: "00:11:22:33:44:55", ssid: "Livebox-1234", freqHz: 2412e6, rssiDb: -65 },
        ],
        [{ mac: "4a:11:22:33:44:55", name: null, rssiDb: -70, isRemoteId: true }],
      ),
      observer("p-1", START),
    );
    expect(index.get("wifi", "d8:3a:dd:e2:4f:1b")).toMatchObject({ isDrone: true, droneReason: "agent", vendor: null });
    expect(index.get("wifi", "02:11:22:33:44:55")).toMatchObject({ isDrone: true, droneReason: "reseau", vendor: "DJI", model: "Tello", isRandomMac: true });
    expect(index.get("wifi", "60:60:1f:00:00:01")).toMatchObject({ isDrone: true, droneReason: "prefixe-mac", vendor: "DJI", isRandomMac: false });
    expect(index.get("wifi", "00:11:22:33:44:55")).toMatchObject({ isDrone: false, droneReason: null, vendor: null });
    expect(index.get("ble", "4a:11:22:33:44:55")).toMatchObject({ isDrone: true, droneReason: "remote-id", isRandomMac: true });
    expect(index.counts()).toEqual({ wifi: 4, ble: 1, drones: 4 });
  });

  test("adresse aléatoire : bit 0x02 du premier octet", () => {
    const index = new EmitterIndex();
    const macs = ["00:00:00:00:00:01", "02:00:00:00:00:01", "06:00:00:00:00:01", "0a:00:00:00:00:01", "0e:00:00:00:00:01", "01:00:00:00:00:01", "fc:00:00:00:00:01", "fd:00:00:00:00:01"];
    index.add(scan([], macs.map((mac) => ({ mac, name: null, rssiDb: -80 }))), observer("p-1", START));
    expect(macs.map((mac) => index.get("ble", mac)!.isRandomMac)).toEqual([false, true, true, true, true, false, false, false]);
  });

  test("borne : on oublie les émetteurs entendus il y a le plus longtemps", () => {
    const index = new EmitterIndex({ capacity: 3 });
    const heard = (mac: string, at: number) => index.add(scan([], [{ mac, name: null, rssiDb: -80 }]), observer("p-1", at));
    heard("00:00:00:00:00:01", START);
    heard("00:00:00:00:00:02", START + 1);
    heard("00:00:00:00:00:03", START + 2);
    heard("00:00:00:00:00:01", START + 3);
    heard("00:00:00:00:00:04", START + 4);
    expect(index.size).toBe(3);
    expect(index.get("ble", "00:00:00:00:00:02")).toBeUndefined();
    expect(index.get("ble", "00:00:00:00:00:01")).toBeDefined();
  });

  test("filtres : type, drones, texte dans nom, adresse et constructeur ; tri et limite", () => {
    const index = new EmitterIndex();
    index.add(scan([{ mac: "60:60:1f:00:00:01", ssid: "chez-moi", freqHz: 2412e6, rssiDb: -65 }, { mac: "00:11:22:33:44:55", ssid: "Livebox", freqHz: 2412e6, rssiDb: -40 }]), observer("p-1", START));
    index.add(scan([], [{ mac: "4a:00:00:00:00:01", name: "Montre", rssiDb: -50 }]), observer("p-1", START + 10));
    const query = (text: string) => index.query(emitterQueryFrom(new URLSearchParams(text)));
    expect(query("").emitters.map((item) => item.mac)[0]).toBe("4a:00:00:00:00:01");
    expect(query("type=wifi").matching).toBe(2);
    expect(query("type=ble").matching).toBe(1);
    expect(query("drones=1").emitters.map((item) => item.mac)).toEqual(["60:60:1f:00:00:01"]);
    expect(query("q=dji").emitters.map((item) => item.mac)).toEqual(["60:60:1f:00:00:01"]);
    expect(query("q=44:55").emitters.map((item) => item.mac)).toEqual(["00:11:22:33:44:55"]);
    expect(query("q=montre").matching).toBe(1);
    expect(query("tri=niveau").emitters[0]!.mac).toBe("00:11:22:33:44:55");
    expect(query("limit=1")).toMatchObject({ matching: 3 });
    expect(query("limit=1").emitters).toHaveLength(1);
    expect(index.query(ALL).matching).toBe(3);
  });
});
