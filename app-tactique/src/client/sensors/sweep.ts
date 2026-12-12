const BIN_DEG = 5;
const BIN_COUNT = 360 / BIN_DEG;

export type SweepResult = { azimuthDeg: number; sigmaDeg: number; coverage: number; peakDb: number };

export class SweepRecorder {
  private readonly bins = new Array<number | null>(BIN_COUNT).fill(null);

  reset(): void {
    this.bins.fill(null);
  }

  add(azimuthDeg: number, valueDb: number): void {
    const index = Math.floor((((azimuthDeg % 360) + 360) % 360) / BIN_DEG) % BIN_COUNT;
    const current = this.bins[index];
    this.bins[index] = current === null || current === undefined ? valueDb : Math.max(current, valueDb);
  }

  values(): readonly (number | null)[] {
    return this.bins;
  }

  result(): SweepResult | null {
    const filled = this.bins.map((value, index) => ({ value, index })).filter((entry): entry is { value: number; index: number } => entry.value !== null);
    if (filled.length < 6) return null;
    const best = filled.reduce((a, b) => (b.value > a.value ? b : a));
    const at = (offset: number) => this.bins[(best.index + offset + BIN_COUNT) % BIN_COUNT] ?? null;
    const left = at(-1);
    const right = at(1);
    let shift = 0;
    if (left !== null && right !== null) {
      const denominator = left - 2 * best.value + right;
      if (denominator !== 0) shift = Math.max(-0.5, Math.min(0.5, (0.5 * (left - right)) / denominator));
    }
    let widthBins = 0;
    for (let offset = 1; offset < BIN_COUNT / 2; offset += 1) {
      const a = at(offset);
      const b = at(-offset);
      if ((a === null || a < best.value - 3) && (b === null || b < best.value - 3)) break;
      widthBins = offset;
    }
    return {
      azimuthDeg: (((best.index + 0.5 + shift) * BIN_DEG) % 360 + 360) % 360,
      sigmaDeg: Math.max(5, Math.min(45, (widthBins + 0.5) * BIN_DEG)),
      coverage: filled.length / BIN_COUNT,
      peakDb: best.value,
    };
  }
}
