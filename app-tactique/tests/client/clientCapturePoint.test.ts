import { expect, test } from "bun:test";
import { ANTENNA_PRESETS, YAGI_ANTENNA } from "../../src/shared/antenna.ts";
import type { CapturePoint, NodeState } from "../../src/shared/protocol.ts";
import { antennaNameOf, isAwaitingCapturePoint, markerNameOf, presetIdOf, withAntenna } from "../../src/client/state/capturePoint.ts";

function node(patch: Partial<NodeState>): NodeState {
  return { nodeId: "n-hk01", name: "HackRF", kind: "sdr", lat: null, lon: null, altM: null, headingDeg: null, pitchDeg: null, lastSeenMs: 0, rssiDb: null, mode: "scan", clockOffsetMs: null, agentClass: "sdr-wide", ...patch };
}

const POINT: CapturePoint = {
  targetNodeId: "n-hk01",
  name: "Toit nord",
  lat: 48.81019,
  lon: 7.83826,
  altM: 162,
  accM: 3.2,
  aimAzimuthDeg: 120,
  antenna: ANTENNA_PRESETS[0]!.antenna,
  antennaLabel: ANTENNA_PRESETS[0]!.label,
  markedBy: "t-4202",
  markedT: 1797080743203,
};

test("un poste radio sans position attend son point de capture, pas un téléphone ni un poste placé", () => {
  expect(isAwaitingCapturePoint(node({}))).toBe(true);
  expect(isAwaitingCapturePoint(node({ agentClass: "pc-wifi" }))).toBe(true);
  expect(isAwaitingCapturePoint(node({ agentClass: "phone-wifi", kind: "phone" }))).toBe(false);
  expect(isAwaitingCapturePoint(node({ lat: 48.8, lon: 7.8 }))).toBe(false);
  expect(isAwaitingCapturePoint(node({ lat: 48.8, lon: 7.8, capturePoint: POINT }))).toBe(false);
});

test("changer d'antenne garde la position, le nom et le cap du point", () => {
  const yagi = ANTENNA_PRESETS.find((preset) => preset.id === "yagi")!;
  expect(withAntenna(POINT, yagi)).toEqual({
    targetNodeId: "n-hk01",
    name: "Toit nord",
    lat: 48.81019,
    lon: 7.83826,
    altM: 162,
    accM: 3.2,
    aimAzimuthDeg: 120,
    antenna: YAGI_ANTENNA,
    antennaLabel: "Yagi",
  });
});

test("nom de l'antenne, préréglage courant et auteur du marquage", () => {
  expect(presetIdOf(POINT, ANTENNA_PRESETS)).toBe("mars-ma-wo-uwb");
  expect(antennaNameOf({ ...POINT, antennaLabel: null, antenna: YAGI_ANTENNA })).toBe("directive 9 dBi");
  expect(antennaNameOf({ ...POINT, antennaLabel: null, antenna: null })).toBeNull();
  expect(markerNameOf(POINT, [node({ nodeId: "t-4202", name: "Téléphone Léa", kind: "phone" })])).toBe("Téléphone Léa");
  expect(markerNameOf(POINT, [])).toBe("t-4202");
  expect(markerNameOf({ ...POINT, markedBy: null }, [])).toBe("serveur");
});
