export function systemNowMs(): number {
  return performance.timeOrigin + performance.now();
}

export type SimulatedClock = { now: () => number; trueOffsetMs: () => number };

export function simulatedClock(skewMs: number, driftPpm: number, realNow: () => number = systemNowMs): SimulatedClock {
  const start = realNow();
  const skewAt = (real: number) => skewMs + (driftPpm * 1e-6) * (real - start);
  return {
    now: () => {
      const real = realNow();
      return real + skewAt(real);
    },
    trueOffsetMs: () => -skewAt(realNow()),
  };
}
