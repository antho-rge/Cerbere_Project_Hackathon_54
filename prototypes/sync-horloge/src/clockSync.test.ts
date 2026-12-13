import { describe, expect, test } from "bun:test";
import { ClockSync, measureExchange } from "./clockSync";

describe("measureExchange", () => {
  test("délais symétriques : offset exact", () => {
    const sample = measureExchange({ t0: 1000, t1: 1510, t2: 1511, t3: 1021 });
    expect(sample.offsetMs).toBe(500);
    expect(sample.delayMs).toBe(20);
  });

  test("asymétrie : l'erreur vaut la moitié de la différence aller/retour", () => {
    const trueOffset = 500;
    const up = 30;
    const down = 10;
    const t0 = 1000;
    const t1 = t0 + up + trueOffset;
    const t2 = t1;
    const t3 = t2 - trueOffset + down;
    const sample = measureExchange({ t0, t1, t2, t3 });
    expect(sample.offsetMs - trueOffset).toBe((up - down) / 2);
  });
});

describe("ClockSync", () => {
  test("garde l'échantillon au délai minimal malgré des pics", () => {
    const sync = new ClockSync({ windowSize: 10, delayToleranceMs: 0 });
    const offset = 200;
    const exchanges = [
      { up: 80, down: 5 },
      { up: 10, down: 10 },
      { up: 5, down: 120 },
    ];
    let local = 10_000;
    for (const { up, down } of exchanges) {
      const t1 = local + up + offset;
      sync.onPong({ type: "pong", t0: local, t1, t2: t1 }, t1 - offset + down);
      local += 1_000;
    }
    expect(sync.estimate()?.offsetMs).toBe(offset);
    expect(sync.estimate()?.delayMs).toBe(20);
    expect(sync.estimate()?.errorBoundMs).toBe(10);
  });

  test("rejette un délai négatif", () => {
    const sync = new ClockSync();
    expect(sync.onPong({ type: "pong", t0: 100, t1: 50, t2: 500 }, 101)).toBeNull();
  });

  test("oublie les échantillons hors fenêtre de temps", () => {
    const sync = new ClockSync({ windowMs: 5_000 });
    sync.onPong({ type: "pong", t0: 0, t1: 1, t2: 1 }, 2);
    sync.onPong({ type: "pong", t0: 10_000, t1: 10_050, t2: 10_050 }, 10_060);
    expect(sync.estimate()?.sampleCount).toBe(1);
  });

  test("compense une dérive de 50 ppm", () => {
    const sync = new ClockSync({ windowMs: 60_000, windowSize: 64 });
    const start = 1_700_000_000_000;
    for (let second = 0; second < 40; second += 1) {
      const local = start + second * 1_000;
      const offset = 300 + 50e-6 * (local - start);
      const t1 = local + 10 + offset;
      sync.onPong({ type: "pong", t0: local, t1, t2: t1 }, local + 20);
    }
    expect(sync.estimate()?.driftPpm).toBeCloseTo(50, 3);
    expect(sync.offsetAt(start + 39_020)).toBeCloseTo(300 + 50e-6 * 39_000, 4);
  });
});
