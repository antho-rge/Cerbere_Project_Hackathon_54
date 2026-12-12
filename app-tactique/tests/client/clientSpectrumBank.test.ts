import { describe, expect, test } from "bun:test";
import type { SpectrumRelayMessage } from "../../src/shared/protocol.ts";
import { bandName, binAt, freqAt, fractionOf, gridValue, heldGrid, resample, ROW_MS, SpectrumBank, spectrumKey } from "../../src/client/state/spectrumBank.ts";

const bins = (count: number, peakAt: number | null = null, peak = -40) => Array.from({ length: count }, (_, index) => (index === peakAt ? peak : -90));

const frame = (patch: Partial<SpectrumRelayMessage>): SpectrumRelayMessage => ({
  type: "spectrumRelay",
  nodeId: "n-1",
  t: 10_000,
  centerHz: 1_000_000_000,
  spanHz: 64_000_000,
  binsDb: bins(64),
  noiseFloorDb: -92,
  band: "essai",
  ...patch,
});

describe("banque de spectres", () => {
  test("range par poste et par bande, sans écraser", () => {
    const bank = new SpectrumBank();
    bank.push(frame({ band: "2g4", centerHz: 2_440_000_000 }));
    bank.push(frame({ band: "5g8", centerHz: 5_800_000_000 }));
    bank.push(frame({ nodeId: "n-2" }));
    expect(bank.bandsOf("n-1").map((history) => history.band)).toEqual(["2g4", "5g8"]);
    expect(bank.nodeIds().sort()).toEqual(["n-1", "n-2"]);
  });

  test("devine la bande d'après la fréquence quand le poste ne la nomme pas", () => {
    expect(bandName({ centerHz: 868_100_000 })).toBe("868");
    expect(bandName({ centerHz: 2_412_000_000 })).toBe("2g4");
    expect(bandName({ centerHz: 5_745_000_000 })).toBe("5g8");
    expect(bandName({ centerHz: 1_000_000_000 })).toBe("1000");
    expect(spectrumKey({ nodeId: "n-1", centerHz: 2_440_000_000 })).toBe("n-1|2g4");
  });

  test("assemble les pas d'un balayage dans une seule bande", () => {
    const bank = new SpectrumBank();
    bank.push(frame({ band: undefined, centerHz: 2_410_000_000, spanHz: 20_000_000, binsDb: bins(64, 32) }));
    const history = bank.push(frame({ band: undefined, centerHz: 2_470_000_000, spanHz: 20_000_000, binsDb: bins(64, 32, -50), t: 10_100 }));
    expect(bank.bandsOf("n-1")).toHaveLength(1);
    expect(history.centerHz - history.spanHz / 2).toBe(2_400_000_000);
    const strongest = (freq: number) => {
      const bin = binAt(history, fractionOf(history, freq));
      return Math.max(...[bin - 1, bin, bin + 1].map((index) => history.latest[index]!));
    };
    expect(strongest(2_410_000_000)).toBe(-40);
    expect(strongest(2_470_000_000)).toBe(-50);
  });

  test("garde les crêtes et sait les effacer", () => {
    const bank = new SpectrumBank();
    bank.push(frame({ binsDb: bins(64, 10, -60) }));
    const history = bank.push(frame({ t: 10_100, binsDb: bins(64, 20, -50) }));
    expect(history.peak[10]).toBe(-60);
    expect(history.peak[20]).toBe(-50);
    expect(history.latest[10]).toBe(-90);
    bank.clearPeaks("n-1");
    expect(history.peak[0]).toBe(-Infinity);
  });

  test("fait défiler la cascade au rythme du temps, pas des messages", () => {
    const bank = new SpectrumBank();
    const start = 100 * ROW_MS;
    bank.push(frame({ t: start, binsDb: bins(64, 0, -50) }));
    const history = bank.push(frame({ t: start + 3 * ROW_MS, binsDb: bins(64, 3, -40) }));
    expect(gridValue(history, 0, 3)).toBe(-40);
    expect(gridValue(history, 3, 0)).toBe(-50);
    expect(Number.isNaN(gridValue(history, 1, 0))).toBe(true);
  });

  test("rééchantillonne une trace plus fine que la bande", () => {
    const columns = resample({ centerHz: 100, spanHz: 40, width: 4 }, { centerHz: 100, spanHz: 40, binsDb: [-90, -80, -70, -60, -50, -40, -30, -20] });
    expect([...columns]).toEqual([-80, -60, -40, -20]);
  });

  test("convertit position et fréquence", () => {
    const history = { centerHz: 2_440_000_000, spanHz: 80_000_000, width: 5 };
    expect(freqAt(history, 0)).toBe(2_400_000_000);
    expect(fractionOf(history, 2_480_000_000)).toBe(1);
    expect(binAt(history, 0.5)).toBe(2);
    expect(binAt(history, 2)).toBe(4);
  });
  test("tient la dernière valeur d'une case quelques lignes, pas indéfiniment", () => {
    const nan = Number.NaN;
    const grid = new Float32Array([nan, 5, nan, nan, 1, nan, nan, nan]);
    const held = heldGrid({ width: 2, grid } as never, 2);
    expect(Array.from(held.filter((_, index) => index % 2 === 0))).toEqual([1, 1, 1, nan]);
    expect(Array.from(held.filter((_, index) => index % 2 === 1))).toEqual([5, nan, nan, nan]);
  });
});
