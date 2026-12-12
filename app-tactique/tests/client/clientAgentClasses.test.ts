import { describe, expect, test } from "bun:test";
import type { NodeState } from "../../src/shared/protocol.ts";
import { captureOf, classOf } from "../../src/client/state/agentClasses.ts";

function node(patch: Partial<NodeState>): NodeState {
  return { nodeId: "n", name: "N", kind: "sdr", lat: null, lon: null, altM: null, headingDeg: null, pitchDeg: null, lastSeenMs: 0, rssiDb: null, mode: "scan", clockOffsetMs: null, ...patch };
}

describe("classe d'agent", () => {
  test("la classe envoyée par le serveur l'emporte", () => {
    expect(classOf(node({ agentClass: "pc-wifi", caps: { fMaxHz: 6e9 } }))).toBe("pc-wifi");
  });

  test("déduite comme le serveur quand elle manque", () => {
    expect(classOf(node({ kind: "ui" }))).toBe("ui");
    expect(classOf(node({ kind: "phone", caps: { radios: ["wifi", "ble"] } }))).toBe("phone-wifi");
    expect(classOf(node({ kind: "sdr", caps: { radios: ["wifi-monitor"] } }))).toBe("pc-wifi");
    expect(classOf(node({ kind: "sdr", caps: { sdr: "none" } }))).toBe("pc-wifi");
    expect(classOf(node({ kind: "sim", caps: { sdr: "hackrf", fMaxHz: 6e9 } }))).toBe("sdr-wide");
    expect(classOf(node({ kind: "sim", caps: { sdr: "rtlsdr", fMaxHz: 1.75e9 } }))).toBe("sdr-narrow");
  });

  test("un téléphone qui ne donne que sa pose n'a pas de classe", () => {
    expect(classOf(node({ kind: "phone" }))).toBeNull();
  });
});

describe("ce que capte un agent", () => {
  test("bandes tirées de la plage de fréquences du SDR", () => {
    const capture = captureOf(node({ caps: { sdr: "hackrf", fMinHz: 1e6, fMaxHz: 6e9 } }), "sdr-wide");
    expect(capture.bands).toEqual(["868 MHz", "2,4 GHz", "5,8 GHz"]);
    expect(capture.hasRemoteId).toBe(false);
  });

  test("radios Wi-Fi seules : 2,4 et 5,8 GHz, Remote ID annoncé", () => {
    const capture = captureOf(node({ kind: "phone", caps: { radios: ["wifi", "ble"], remoteId: true } }), "phone-wifi");
    expect(capture.radios).toEqual(["Wi-Fi", "Bluetooth"]);
    expect(capture.bands).toEqual(["2,4 GHz", "5,8 GHz"]);
    expect(capture.hasRemoteId).toBe(true);
    expect(capture.isAssumed).toBe(false);
  });

  test("sans caps, valeurs par défaut de la classe, marquées supposées", () => {
    const capture = captureOf(node({ kind: "phone" }), "phone-wifi");
    expect(capture.isAssumed).toBe(true);
    expect(capture.hasRemoteId).toBe(true);
  });
});
