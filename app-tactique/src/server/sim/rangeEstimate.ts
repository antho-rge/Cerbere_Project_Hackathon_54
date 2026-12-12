import { gaussian, type Rng } from "./random.ts";

export const PASSIVE_RANGE_SIGMA_DB = 8;
const ASSUMED_PATH_LOSS_EXPONENT = 2.5;
const SHOT_SHARE = 0.35;
const LOG_SIGMA = (PASSIVE_RANGE_SIGMA_DB * Math.LN10) / (10 * ASSUMED_PATH_LOSS_EXPONENT);

export type RangeEstimate = { rangeM: number; rangeSigmaM: number };

export class PassiveRangeEstimator {
  private readonly biases = new Map<string, number>();
  private readonly rng: Rng;

  constructor(rng: Rng) {
    this.rng = rng;
  }

  estimate(emitterId: string, trueRangeM: number): RangeEstimate {
    const bias = this.biasOf(emitterId);
    const shot = gaussian(this.rng) * LOG_SIGMA * SHOT_SHARE;
    const rangeM = Math.max(1, trueRangeM * Math.exp(bias + shot));
    return { rangeM: Math.round(rangeM * 10) / 10, rangeSigmaM: Math.round(rangeM * (Math.exp(LOG_SIGMA) - 1) * 10) / 10 };
  }

  private biasOf(emitterId: string): number {
    const known = this.biases.get(emitterId);
    if (known !== undefined) return known;
    const drawn = gaussian(this.rng) * LOG_SIGMA * Math.sqrt(1 - SHOT_SHARE * SHOT_SHARE);
    this.biases.set(emitterId, drawn);
    return drawn;
  }
}
