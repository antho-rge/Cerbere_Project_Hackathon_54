import { cellCenter, type GridSpec } from "./likelihood.ts";

export type PosteriorSummary = {
  meanX: number;
  meanY: number;
  cep50M: number;
  cep90M: number;
  ellipse: { majorM: number; minorM: number; angleDeg: number };
  peakShare: number;
  peakX: number;
  peakY: number;
  localShare: number;
};

const CHI2_2DOF_90 = 4.605;
const MAX_KERNEL_RADIUS_CELLS = 40;
const LOCAL_RADIUS_M = 250;
const MEAN_SHIFT_ITERATIONS = 4;

export class GridPosterior {
  readonly grid: GridSpec;
  private probabilities: Float64Array;
  private readonly prior: Float64Array;

  constructor(grid: GridSpec, prior?: Float64Array) {
    this.grid = grid;
    this.prior = prior ?? new Float64Array(grid.cols * grid.rows).fill(1 / (grid.cols * grid.rows));
    this.probabilities = Float64Array.from(this.prior);
  }

  get values(): Float64Array {
    return this.probabilities;
  }

  predict(motionSigmaM: number, uniformMix: number): void {
    const sigmaCells = motionSigmaM / this.grid.cellM;
    if (sigmaCells > 0.2) this.probabilities = gaussianBlur(this.probabilities, this.grid.cols, this.grid.rows, sigmaCells);
    for (let index = 0; index < this.probabilities.length; index += 1) {
      this.probabilities[index] = (1 - uniformMix) * this.probabilities[index]! + uniformMix * this.prior[index]!;
    }
    normalize(this.probabilities);
  }

  update(logLikelihood: Float64Array, temperature: number): void {
    let maxLog = -Infinity;
    for (const value of logLikelihood) if (value > maxLog) maxLog = value;
    if (!Number.isFinite(maxLog)) return;
    for (let index = 0; index < this.probabilities.length; index += 1) {
      this.probabilities[index] = this.probabilities[index]! * Math.exp(temperature * (logLikelihood[index]! - maxLog));
    }
    if (!normalize(this.probabilities)) this.probabilities = Float64Array.from(this.prior);
  }

  summarize(): PosteriorSummary {
    return summarizeDistribution(this.grid, this.probabilities);
  }

  credibleLevelAt(x: number, y: number): number {
    const col = Math.floor((x - this.grid.originX) / this.grid.cellM);
    const row = Math.floor((y - this.grid.originY) / this.grid.cellM);
    if (col < 0 || row < 0 || col >= this.grid.cols || row >= this.grid.rows) return 1;
    const density = this.probabilities[row * this.grid.cols + col]!;
    let denserMass = 0;
    for (const value of this.probabilities) if (value > density) denserMass += value;
    return denserMass;
  }

  toBytes(): Uint8Array {
    let maxValue = 0;
    for (const value of this.probabilities) if (value > maxValue) maxValue = value;
    const bytes = new Uint8Array(this.probabilities.length);
    if (maxValue <= 0) return bytes;
    for (let index = 0; index < bytes.length; index += 1) {
      bytes[index] = Math.round((255 * this.probabilities[index]!) / maxValue);
    }
    return bytes;
  }
}

export function gaussianPrior(grid: GridSpec, centerX: number, centerY: number, radiusM: number): Float64Array {
  const prior = new Float64Array(grid.cols * grid.rows);
  forEachCell(grid, prior, (x, y, _p, index) => {
    prior[index] = Math.exp(-((x - centerX) ** 2 + (y - centerY) ** 2) / (2 * radiusM * radiusM));
  });
  normalize(prior);
  return prior;
}

export function summarizeDistribution(grid: GridSpec, probabilities: Float64Array): PosteriorSummary {
  let peak = 0;
  let peakX = 0;
  let peakY = 0;
  forEachCell(grid, probabilities, (x, y, p) => {
    if (p > peak) {
      peak = p;
      peakX = x;
      peakY = y;
    }
  });
  let centerX = peakX;
  let centerY = peakY;
  let localShare = 0;
  for (let iteration = 0; iteration < MEAN_SHIFT_ITERATIONS; iteration += 1) {
    let sumX = 0;
    let sumY = 0;
    let mass = 0;
    forEachCell(grid, probabilities, (x, y, p) => {
      if (Math.hypot(x - centerX, y - centerY) > LOCAL_RADIUS_M) return;
      sumX += p * x;
      sumY += p * y;
      mass += p;
    });
    if (mass <= 0) break;
    centerX = sumX / mass;
    centerY = sumY / mass;
    localShare = mass;
  }
  let sxx = 0;
  let syy = 0;
  let sxy = 0;
  let windowMass = 0;
  const radial: { distance: number; p: number }[] = [];
  forEachCell(grid, probabilities, (x, y, p) => {
    const dx = x - centerX;
    const dy = y - centerY;
    const distance = Math.hypot(dx, dy);
    if (p > 1e-9) radial.push({ distance, p });
    if (distance > 2 * LOCAL_RADIUS_M) return;
    sxx += p * dx * dx;
    syy += p * dy * dy;
    sxy += p * dx * dy;
    windowMass += p;
  });
  radial.sort((a, b) => a.distance - b.distance);
  const scale = windowMass > 0 ? 1 / windowMass : 1;
  return {
    meanX: centerX,
    meanY: centerY,
    cep50M: radiusContaining(radial, 0.5, grid.cellM),
    cep90M: radiusContaining(radial, 0.9, grid.cellM),
    ellipse: ellipseFromCovariance(sxx * scale, syy * scale, sxy * scale),
    peakShare: peak,
    peakX,
    peakY,
    localShare,
  };
}

function forEachCell(grid: GridSpec, probabilities: Float64Array, visit: (x: number, y: number, p: number, index: number) => void): void {
  for (let row = 0; row < grid.rows; row += 1) {
    for (let col = 0; col < grid.cols; col += 1) {
      const center = cellCenter(grid, col, row);
      const index = row * grid.cols + col;
      visit(center.x, center.y, probabilities[index]!, index);
    }
  }
}

function radiusContaining(sorted: { distance: number; p: number }[], share: number, cellM: number): number {
  let cumulative = 0;
  for (const entry of sorted) {
    cumulative += entry.p;
    if (cumulative >= share) return Math.max(cellM / 2, entry.distance);
  }
  return sorted.at(-1)?.distance ?? 0;
}

export function ellipseFromCovariance(sxx: number, syy: number, sxy: number): { majorM: number; minorM: number; angleDeg: number } {
  const trace = sxx + syy;
  const discriminant = Math.sqrt(Math.max(0, ((sxx - syy) / 2) ** 2 + sxy * sxy));
  const lambdaMajor = trace / 2 + discriminant;
  const lambdaMinor = Math.max(0, trace / 2 - discriminant);
  const angleFromEast = 0.5 * Math.atan2(2 * sxy, sxx - syy);
  const azimuth = (90 - (angleFromEast * 180) / Math.PI + 360) % 180;
  return {
    majorM: Math.sqrt(CHI2_2DOF_90 * lambdaMajor),
    minorM: Math.sqrt(CHI2_2DOF_90 * lambdaMinor),
    angleDeg: azimuth,
  };
}

function normalize(values: Float64Array): boolean {
  let total = 0;
  for (const value of values) total += value;
  if (!(total > 0) || !Number.isFinite(total)) return false;
  for (let index = 0; index < values.length; index += 1) values[index] = values[index]! / total;
  return true;
}

function gaussianBlur(source: Float64Array, cols: number, rows: number, sigmaCells: number): Float64Array {
  const kernel = gaussianKernel(sigmaCells);
  const radius = (kernel.length - 1) / 2;
  const horizontal = new Float64Array(source.length);
  for (let row = 0; row < rows; row += 1) {
    for (let col = 0; col < cols; col += 1) {
      let sum = 0;
      let weight = 0;
      for (let k = -radius; k <= radius; k += 1) {
        const c = col + k;
        if (c < 0 || c >= cols) continue;
        const w = kernel[k + radius]!;
        sum += w * source[row * cols + c]!;
        weight += w;
      }
      horizontal[row * cols + col] = sum / weight;
    }
  }
  const result = new Float64Array(source.length);
  for (let row = 0; row < rows; row += 1) {
    for (let col = 0; col < cols; col += 1) {
      let sum = 0;
      let weight = 0;
      for (let k = -radius; k <= radius; k += 1) {
        const r = row + k;
        if (r < 0 || r >= rows) continue;
        const w = kernel[k + radius]!;
        sum += w * horizontal[r * cols + col]!;
        weight += w;
      }
      result[row * cols + col] = sum / weight;
    }
  }
  return result;
}

function gaussianKernel(sigma: number): Float64Array {
  const radius = Math.min(MAX_KERNEL_RADIUS_CELLS, Math.max(1, Math.ceil(sigma * 3)));
  const kernel = new Float64Array(2 * radius + 1);
  for (let k = -radius; k <= radius; k += 1) kernel[k + radius] = Math.exp(-(k * k) / (2 * sigma * sigma));
  return kernel;
}
