import { expect, test } from "bun:test";
import { deduceAgentClass } from "../../src/shared/agentClass.ts";
import { decodeClientMessage } from "../../src/shared/codec.ts";
import { scanPlanFor } from "../../src/shared/bands.ts";

test("classe d'agent : déclarée, sinon déduite selon la règle du protocole", () => {
  expect(deduceAgentClass({ kind: "sdr", agentClass: "pc-wifi" })).toBe("pc-wifi");
  expect(deduceAgentClass({ kind: "ui" })).toBe("ui");
  expect(deduceAgentClass({ kind: "phone", caps: { radios: ["wifi", "ble"] } })).toBe("phone-wifi");
  expect(deduceAgentClass({ kind: "sdr", caps: { sdr: "none", radios: ["ble", "wifi"], fMaxHz: 5.9e9 } })).toBe("pc-wifi");
  expect(deduceAgentClass({ kind: "sdr", caps: { radios: ["wifi-monitor"] } })).toBe("pc-wifi");
  expect(deduceAgentClass({ kind: "central", caps: { sdr: "rsa306b", fMaxHz: 6.2e9 } })).toBe("sdr-wide");
  expect(deduceAgentClass({ kind: "sdr", caps: { sdr: "hackrf", radios: ["sdr"], fMaxHz: 6e9 } })).toBe("sdr-wide");
  expect(deduceAgentClass({ kind: "sdr", caps: { fMaxHz: 1.75e9 } })).toBe("sdr-narrow");
  expect(deduceAgentClass({ kind: "sdr" })).toBe("sdr-narrow");
  expect(deduceAgentClass({ kind: "phone" })).toBeNull();
});

test("codec : agentClass, champs Wi-Fi de detection et remoteid acceptés, valeurs fausses refusées", () => {
  expect(decodeClientMessage(JSON.stringify({ type: "hello", nodeId: "a", name: "A", kind: "phone", agentClass: "phone-wifi" })).ok).toBe(true);
  expect(decodeClientMessage(JSON.stringify({ type: "hello", nodeId: "a", name: "A", kind: "phone", agentClass: "tablette" })).ok).toBe(false);
  const detection = {
    type: "detection",
    nodeId: "a",
    t: 1,
    freqHz: 2_437_000_000,
    bwHz: 20_000_000,
    rssiDb: -70,
    snrDb: 25,
    signature: "wifi",
    confidence: 0.9,
    source: "wifi-ap",
    mac: "90:03:b7:11:22:33",
    ssid: "ANAFI-1",
    reason: "SSID",
  };
  expect(decodeClientMessage(JSON.stringify(detection)).ok).toBe(true);
  expect(decodeClientMessage(JSON.stringify({ ...detection, source: "radar" })).ok).toBe(false);
  const remoteId = { type: "remoteid", nodeId: "a", t: 1, transport: "ble4", rssiDb: -71, uasId: "X", drone: { lat: 48, lon: 6 }, pilot: null };
  expect(decodeClientMessage(JSON.stringify(remoteId)).ok).toBe(true);
  expect(decodeClientMessage(JSON.stringify({ ...remoteId, rssiDb: "fort" })).ok).toBe(false);
});

test("plan de balayage : 2,4 et 5,8 GHz pour un SDR large bande, 868 MHz seulement pour un RTL-SDR", () => {
  const wide = scanPlanFor(1e6, 6e9);
  expect(wide.map(([low]) => low)).toEqual([2_400_000_000, 5_725_000_000]);
  const narrow = scanPlanFor(24e6, 1.75e9);
  expect(narrow.some(([low]) => low >= 2.4e9)).toBe(false);
  expect(narrow.some(([low, high]) => low <= 868e6 && high >= 868e6)).toBe(true);
});
