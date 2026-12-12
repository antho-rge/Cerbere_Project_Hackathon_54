import { expect, test } from "bun:test";
import { amplitudeFromIq, decodeIq } from "../../src/server/iqPower.ts";
import { synthesizeCu8 } from "../../src/server/sim/iqSynth.ts";
import { seededRng } from "../../src/server/sim/random.ts";
import { bytesToBase64 } from "../../src/shared/codec.ts";

test("cu8, cs8 et cs16 sont décodés autour de zéro", () => {
  expect([...decodeIq("cu8", Uint8Array.from([0, 255]))].map((value) => Math.round(value))).toEqual([-1, 1]);
  expect([...decodeIq("cs8", Uint8Array.from([0x80, 0x7f]))].map((value) => Math.round(value * 100) / 100)).toEqual([-1, 0.99]);
  expect([...decodeIq("cs16", Uint8Array.from([0x00, 0x80, 0xff, 0x7f]))].map((value) => Math.round(value))).toEqual([-1, 1]);
});

test("l'amplitude déduite de l'I/Q monte quand un signal est présent", () => {
  const rng = seededRng(1);
  const noiseOnly = synthesizeCu8(4096, 2_400_000, -55, [], rng);
  const withSignal = synthesizeCu8(4096, 2_400_000, -55, [{ offsetHz: 200_000, powerDbfs: -30, bwHz: 500_000, binWidthHz: 9375 }], rng);
  const message = (dataB64: string) => ({ type: "iq" as const, nodeId: "n", t0: 0, centerHz: 866e6, rateHz: 2.4e6, format: "cu8" as const, dataB64 });
  const quiet = amplitudeFromIq(message(noiseOnly))!;
  const loud = amplitudeFromIq(message(withSignal))!;
  expect(quiet.samplesDb.length).toBe(32);
  const mean = (values: number[]) => values.reduce((sum, value) => sum + value, 0) / values.length;
  expect(mean(loud.samplesDb) - mean(quiet.samplesDb)).toBeGreaterThan(15);
  expect(Math.abs(mean(quiet.samplesDb) + 55)).toBeLessThan(6);
  expect(amplitudeFromIq(message(bytesToBase64(new Uint8Array(10))))).toBeNull();
});
