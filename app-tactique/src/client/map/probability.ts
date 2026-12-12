export type MassThresholds = { inner: number; outer: number; peak: number };

export const INNER_MASS = 0.5;
export const OUTER_MASS = 0.9;

export function massThresholds(values: ArrayLike<number>, inner = INNER_MASS, outer = OUTER_MASS): MassThresholds | null {
  const histogram = new Float64Array(256);
  let total = 0;
  let peak = 0;
  for (let index = 0; index < values.length; index += 1) {
    const value = Math.max(0, Math.min(255, Math.round(values[index] ?? 0)));
    histogram[value]! += value;
    total += value;
    if (value > peak) peak = value;
  }
  if (total === 0) return null;
  let cumulative = 0;
  let innerLevel = -1;
  let outerLevel = -1;
  for (let level = 255; level >= 1; level -= 1) {
    cumulative += histogram[level]!;
    if (innerLevel < 0 && cumulative >= inner * total) innerLevel = level;
    if (outerLevel < 0 && cumulative >= outer * total) {
      outerLevel = level;
      break;
    }
  }
  return { inner: Math.max(1, innerLevel), outer: Math.max(1, outerLevel < 0 ? 1 : outerLevel), peak };
}

export function confidenceOf(thresholds: MassThresholds | null, cellCount: number, outerCells: number): number {
  if (!thresholds || cellCount === 0) return 0;
  const spread = outerCells / cellCount;
  return Math.max(0.25, Math.min(1, 1 - spread * 1.5));
}

export function shade(level: number, low: [number, number, number], high: [number, number, number]): [number, number, number] {
  const mix = Math.max(0, Math.min(1, level));
  const eased = mix * mix * (3 - 2 * mix);
  return [Math.round(low[0] + (high[0] - low[0]) * eased), Math.round(low[1] + (high[1] - low[1]) * eased), Math.round(low[2] + (high[2] - low[2]) * eased)];
}
