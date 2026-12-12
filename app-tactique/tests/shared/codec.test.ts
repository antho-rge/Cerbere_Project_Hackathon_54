import { expect, test } from "bun:test";
import { base64ToBytes, bytesToBase64, decodeClientMessage, encodeMessage } from "../../src/shared/codec.ts";

test("les exemples du protocole v1 sont acceptés", () => {
  const examples = [
    { type: "hello", nodeId: "n-3f2a", name: "Alpha", kind: "sdr", pairedWith: "n-91bc", caps: { sdr: "rtlsdr", fMinHz: 24e6, fMaxHz: 1.75e9, maxRateHz: 2.4e6, iq: true, calDbm: null } },
    { type: "ping", t0: 1765500000000 },
    { type: "pose", nodeId: "n-91bc", t: 1765500000123, lat: 48.6921, lon: 6.1844, altM: 212, accM: 4.5, headingDeg: 271.5, pitchDeg: -12, rollDeg: 1.5, headingAccDeg: 8 },
    { type: "spectrum", nodeId: "n-3f2a", t: 1765500000200, centerHz: 868e6, spanHz: 2.4e6, binsDb: [-71.2, -70.9], noiseFloorDb: -72.5 },
    { type: "detection", nodeId: "n-3f2a", t: 1765500000200, freqHz: 868.4e6, bwHz: 5e5, rssiDb: -41, snrDb: 31.5, signature: "elrs", confidence: 0.8 },
    { type: "amplitude", nodeId: "n-3f2a", t0: 1765500000000, dtMs: 20, freqHz: 868.4e6, bwHz: 5e5, samplesDb: [-41, -40.6, -43.1] },
    { type: "iq", nodeId: "n-3f2a", t0: 1765500000000, centerHz: 868.4e6, rateHz: 1e6, format: "cu8", dataB64: "AAEC" },
    { type: "bearing", nodeId: "n-3f2a", t: 1, freqHz: 868e6, azimuthDeg: 120, sigmaDeg: 10, method: "sweep" },
    { type: "clock", nodeId: "n-3f2a", offsetMs: 12, delayMs: 40 },
    { type: "control", command: { action: "resetTracks" } },
  ];
  for (const example of examples) {
    const decoded = decodeClientMessage(JSON.stringify(example));
    expect(decoded.ok).toBe(true);
  }
});

test("les champs en plus du nœud Python sont tolérés", () => {
  const decoded = decodeClientMessage(
    JSON.stringify({ type: "detection", nodeId: "n", t: 1, freqHz: 1, bwHz: 1, rssiDb: 1, snrDb: 1, signature: "elrs", confidence: 1, hint: "x", hopping: true, seq: 3 }),
  );
  expect(decoded.ok).toBe(true);
});

test("les messages invalides sont refusés avec une raison", () => {
  const cases: [string, string][] = [
    ["pas du json", "message JSON objet attendu"],
    [JSON.stringify({ type: "inconnu" }), "type inconnu: inconnu"],
    [JSON.stringify({ type: "detection", nodeId: "n", t: 1, freqHz: 1, bwHz: 1, rssiDb: 1, snrDb: 1, signature: "lora", confidence: 1 }), "detection.signature"],
    [JSON.stringify({ type: "amplitude", nodeId: "n", t0: 1, dtMs: 20, freqHz: 1, bwHz: 1, samplesDb: [1, "x"] }), "amplitude.samplesDb"],
    [JSON.stringify({ type: "hello", nodeId: "", name: "a", kind: "sdr" }), "hello.nodeId"],
    [JSON.stringify({ type: "control", command: {} }), "control.command.action"],
  ];
  for (const [raw, reason] of cases) {
    const decoded = decodeClientMessage(raw);
    expect(decoded.ok).toBe(false);
    if (!decoded.ok) expect(decoded.reason).toBe(reason);
  }
});

test("base64 aller-retour, y compris un grand tampon", () => {
  const bytes = Uint8Array.from({ length: 100_000 }, (_, index) => (index * 31) % 256);
  expect(base64ToBytes(bytesToBase64(bytes))).toEqual(bytes);
  expect(encodeMessage({ type: "ping", t0: 1 })).toBe('{"type":"ping","t0":1}');
});
