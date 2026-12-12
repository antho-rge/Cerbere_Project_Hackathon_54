import { antennaGainDb } from "../../shared/antenna.ts";
import { DEG, azimuthOfLocal, signedAngleDiffDeg } from "../../shared/geo.ts";
import type { Antenna } from "../../shared/protocol.ts";

export type GridSpec = { originX: number; originY: number; cellM: number; cols: number; rows: number };

export type RssObservation = {
  nodeId: string;
  x: number;
  y: number;
  altM: number;
  rssDb: number;
  isDetected: boolean;
  headingDeg: number | null;
  antenna: Antenna | null;
  sigmaDb?: number;
};

export type TxPowerPrior = { meanDb: number; sigmaDb: number };

export type BearingObservation = { x: number; y: number; azimuthDeg: number; sigmaDeg: number; ageS?: number };

export type RangeObservation = { x: number; y: number; rangeM: number; sigmaM: number | null; ageS?: number };

export type LikelihoodParams = {
  pathLossExponent: number;
  shadowingSigmaDb: number;
  assumedAltM: number;
  bearingSigmaFloorDeg: number;
  txPrior?: TxPowerPrior | null;
};

const MIN_DISTANCE_M = 5;
const GROUND_ALT_M = 1.5;
const HIGH_ALT_M = 100;
const BEARING_OUTLIER_SHARE = 0.1;
const RANGE_OUTLIER_SHARE = 0.1;
const RANGE_MIN_LOG_SIGMA = 0.1;
const RANGE_DEFAULT_LOG_SIGMA = 0.7;
const RANGE_OUTLIER_LOG_SPAN = Math.log(100);
export const AGE_DRIFT_MS = 5;
const LOG_SQRT_2PI = 0.5 * Math.log(2 * Math.PI);

export function cellCenter(grid: GridSpec, col: number, row: number): { x: number; y: number } {
  return { x: grid.originX + (col + 0.5) * grid.cellM, y: grid.originY + (row + 0.5) * grid.cellM };
}

export function candidateHeights(assumedAltM: number): number[] {
  return [...new Set([GROUND_ALT_M, assumedAltM, HIGH_ALT_M])];
}

export function predictedRelativeRss(
  observation: Pick<RssObservation, "x" | "y" | "altM" | "headingDeg" | "antenna">,
  targetX: number,
  targetY: number,
  targetAltM: number,
  pathLossExponent: number,
): number {
  const dx = targetX - observation.x;
  const dy = targetY - observation.y;
  const dz = targetAltM - observation.altM;
  const distance = Math.max(MIN_DISTANCE_M, Math.hypot(dx, dy, dz));
  const pathLoss = 10 * pathLossExponent * Math.log10(distance);
  return gainTowards(observation, dx, dy) - pathLoss;
}

function gainTowards(observation: Pick<RssObservation, "headingDeg" | "antenna">, dx: number, dy: number): number {
  if (!observation.antenna || observation.headingDeg === null) return 0;
  const offBoresight = Math.abs(signedAngleDiffDeg(azimuthOfLocal(dx, dy), observation.headingDeg));
  return antennaGainDb(observation.antenna, offBoresight);
}

export function rssLogLikelihoodAt(
  x: number,
  y: number,
  targetAltM: number,
  detected: RssObservation[],
  silent: RssObservation[],
  params: LikelihoodParams,
): number {
  let weightSum = 0;
  let weightedSum = 0;
  const residuals = detected.map((observation) => {
    const residual = observation.rssDb - predictedRelativeRss(observation, x, y, targetAltM, params.pathLossExponent);
    const weight = 1 / sigmaOf(observation, params) ** 2;
    weightSum += weight;
    weightedSum += weight * residual;
    return { residual, weight };
  });
  const mean = weightedSum / weightSum;
  let value = 0;
  for (const { residual, weight } of residuals) value -= (weight * (residual - mean) ** 2) / 2;
  if (params.txPrior) value -= (mean - params.txPrior.meanDb) ** 2 / (2 * (1 / weightSum + params.txPrior.sigmaDb ** 2));
  for (const observation of silent) {
    const predicted = mean + predictedRelativeRss(observation, x, y, targetAltM, params.pathLossExponent);
    value += logNormalCdf((observation.rssDb - predicted) / sigmaOf(observation, params));
  }
  return value;
}

function sigmaOf(observation: RssObservation, params: LikelihoodParams): number {
  return observation.sigmaDb ?? params.shadowingSigmaDb;
}

export function bearingLogLikelihoodAt(x: number, y: number, bearing: BearingObservation, sigmaFloorDeg: number): number {
  const predicted = azimuthOfLocal(x - bearing.x, y - bearing.y);
  const error = signedAngleDiffDeg(bearing.azimuthDeg, predicted) * DEG;
  const driftRad = Math.atan2(AGE_DRIFT_MS * (bearing.ageS ?? 0), Math.max(MIN_DISTANCE_M, Math.hypot(x - bearing.x, y - bearing.y)));
  const sigma = Math.hypot(Math.max(sigmaFloorDeg, bearing.sigmaDeg) * DEG, driftRad);
  const gaussian = Math.exp(-0.5 * (error / sigma) ** 2 - LOG_SQRT_2PI) / sigma;
  return Math.log((1 - BEARING_OUTLIER_SHARE) * gaussian + BEARING_OUTLIER_SHARE / (2 * Math.PI));
}

export function rangeLogSigma(range: Pick<RangeObservation, "rangeM" | "sigmaM">): number {
  if (range.sigmaM === null || !(range.sigmaM > 0)) return RANGE_DEFAULT_LOG_SIGMA;
  return Math.max(RANGE_MIN_LOG_SIGMA, Math.log(1 + range.sigmaM / range.rangeM));
}

export function rangeLogLikelihoodAt(x: number, y: number, range: RangeObservation, assumedAltM: number): number {
  const slant = Math.max(MIN_DISTANCE_M, Math.hypot(x - range.x, y - range.y, assumedAltM - GROUND_ALT_M));
  const sigma = Math.hypot(rangeLogSigma(range), (AGE_DRIFT_MS * (range.ageS ?? 0)) / Math.max(range.rangeM, slant));
  const error = Math.log(slant) - Math.log(range.rangeM);
  const gaussian = Math.exp(-0.5 * (error / sigma) ** 2 - LOG_SQRT_2PI) / sigma;
  return Math.log((1 - RANGE_OUTLIER_SHARE) * gaussian + RANGE_OUTLIER_SHARE / RANGE_OUTLIER_LOG_SPAN);
}

export function computeLogLikelihood(
  grid: GridSpec,
  rssObservations: RssObservation[],
  bearings: BearingObservation[],
  params: LikelihoodParams,
  ranges: RangeObservation[] = [],
): Float64Array {
  const logLikelihood = new Float64Array(grid.cols * grid.rows);
  const detected = rssObservations.filter((observation) => observation.isDetected);
  const silent = rssObservations.filter((observation) => !observation.isDetected);
  const useRss = canUseRss(rssObservations, params.txPrior ?? null);
  const heights = candidateHeights(params.assumedAltM);
  const perHeight = new Float64Array(heights.length);
  for (let row = 0; row < grid.rows; row += 1) {
    for (let col = 0; col < grid.cols; col += 1) {
      const center = cellCenter(grid, col, row);
      let value = 0;
      if (useRss) {
        heights.forEach((height, index) => {
          perHeight[index] = rssLogLikelihoodAt(center.x, center.y, height, detected, silent, params);
        });
        value += logMeanExp(perHeight);
      }
      for (const bearing of bearings) value += bearingLogLikelihoodAt(center.x, center.y, bearing, params.bearingSigmaFloorDeg);
      for (const range of ranges) value += rangeLogLikelihoodAt(center.x, center.y, range, params.assumedAltM);
      logLikelihood[row * grid.cols + col] = value;
    }
  }
  return logLikelihood;
}

function canUseRss(rssObservations: RssObservation[], txPrior: TxPowerPrior | null): boolean {
  const detectedCount = rssObservations.filter((observation) => observation.isDetected).length;
  if (txPrior) return detectedCount >= 1;
  return detectedCount >= 2 && rssObservations.length >= 3;
}

export function hasEnoughObservations(
  rssObservations: RssObservation[],
  bearings: BearingObservation[],
  txPrior: TxPowerPrior | null = null,
  rangeCount = 0,
): boolean {
  const detectedCount = rssObservations.filter((observation) => observation.isDetected).length;
  if (canUseRss(rssObservations, txPrior) || bearings.length >= 2 || (detectedCount >= 2 && bearings.length >= 1)) return true;
  if (rangeCount === 0) return false;
  return rangeCount >= 2 || bearings.length >= 1 || detectedCount >= 2;
}

export function logMeanExp(values: ArrayLike<number>): number {
  let max = -Infinity;
  for (let index = 0; index < values.length; index += 1) max = Math.max(max, values[index]!);
  if (!Number.isFinite(max)) return max;
  let sum = 0;
  for (let index = 0; index < values.length; index += 1) sum += Math.exp(values[index]! - max);
  return max + Math.log(sum / values.length);
}

export function logNormalCdf(z: number): number {
  if (z > 6) return 0;
  if (z < -30) return -0.5 * z * z - Math.log(-z) - 0.9189385332;
  return Math.log(Math.max(1e-300, 0.5 * erfc(-z / Math.SQRT2)));
}

function erfc(x: number): number {
  const z = Math.abs(x);
  const t = 1 / (1 + 0.5 * z);
  const r =
    t *
    Math.exp(
      -z * z -
        1.26551223 +
        t * (1.00002368 + t * (0.37409196 + t * (0.09678418 + t * (-0.18628806 + t * (0.27886807 + t * (-1.13520398 + t * (1.48851587 + t * (-0.82215223 + t * 0.17087277)))))))),
    );
  return x >= 0 ? r : 2 - r;
}
