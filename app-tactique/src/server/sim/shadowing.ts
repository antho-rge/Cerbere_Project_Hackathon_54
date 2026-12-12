import { gaussian, seededRng } from "./random.ts";

const FEATURE_COUNT = 48;

export type ShadowingField = (x: number, y: number) => number;

export function makeShadowingField(seed: number, correlationM: number): ShadowingField {
  const rng = seededRng(seed);
  const features = Array.from({ length: FEATURE_COUNT }, () => ({
    wx: gaussian(rng) / correlationM,
    wy: gaussian(rng) / correlationM,
    phase: rng() * 2 * Math.PI,
  }));
  const scale = Math.sqrt(2 / FEATURE_COUNT);
  return (x, y) => {
    let sum = 0;
    for (const feature of features) sum += Math.cos(feature.wx * x + feature.wy * y + feature.phase);
    return scale * sum;
  };
}
