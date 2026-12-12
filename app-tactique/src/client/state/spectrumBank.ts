import type { SpectrumMark, SpectrumRelayMessage } from "../../shared/protocol.ts";

export const HISTORY_MS = 120_000;
export const HISTORY_ROWS = 240;
export const ROW_MS = HISTORY_MS / HISTORY_ROWS;

export type BandHistory = {
  key: string;
  nodeId: string;
  band: string;
  centerHz: number;
  spanHz: number;
  width: number;
  latest: Float32Array;
  peak: Float32Array;
  grid: Float32Array;
  rowT: number;
  floorDb: number;
  marks: SpectrumMark[];
  lastT: number;
  frameTimes: number[];
};

const KNOWN_BANDS: Record<string, [number, number]> = {
  "433": [433_050_000, 434_790_000],
  "868": [863_000_000, 870_000_000],
  "915": [902_000_000, 928_000_000],
  "1g2": [1_240_000_000, 1_300_000_000],
  "2g4": [2_400_000_000, 2_483_500_000],
  "5g2": [5_150_000_000, 5_350_000_000],
  "5g8": [5_650_000_000, 5_925_000_000],
};

export function bandName(message: Pick<SpectrumRelayMessage, "band" | "centerHz">): string {
  const named = message.band?.trim();
  if (named) return named;
  const known = Object.entries(KNOWN_BANDS).find(([, [low, high]]) => message.centerHz >= low && message.centerHz <= high);
  return known ? known[0] : `${Math.round(message.centerHz / 1e6)}`;
}

export function spectrumKey(message: Pick<SpectrumRelayMessage, "nodeId" | "band" | "centerHz">): string {
  return `${message.nodeId}|${bandName(message)}`;
}

function estimateFloor(bins: ArrayLike<number>): number {
  const sorted = Array.from(bins).filter(Number.isFinite).sort((a, b) => a - b);
  return sorted[Math.floor(sorted.length * 0.2)] ?? -100;
}

function messageRange(message: SpectrumRelayMessage): [number, number] {
  return [message.centerHz - message.spanHz / 2, message.centerHz + message.spanHz / 2];
}

function bandRange(message: SpectrumRelayMessage): [number, number] {
  const [low, high] = messageRange(message);
  const known = KNOWN_BANDS[bandName(message)];
  return known ? [Math.min(low, known[0]), Math.max(high, known[1])] : [low, high];
}

function emptyHistory(message: SpectrumRelayMessage, range: [number, number]): BandHistory {
  const [low, high] = range;
  const ratio = (high - low) / Math.max(1, message.spanHz);
  const width = Math.max(64, Math.min(1024, Math.round(message.binsDb.length * ratio)));
  return {
    key: spectrumKey(message),
    nodeId: message.nodeId,
    band: bandName(message),
    centerHz: (low + high) / 2,
    spanHz: high - low,
    width,
    latest: new Float32Array(width).fill(Number.NaN),
    peak: new Float32Array(width).fill(-Infinity),
    grid: new Float32Array(width * HISTORY_ROWS).fill(Number.NaN),
    rowT: Math.floor(message.t / ROW_MS) * ROW_MS,
    floorDb: message.noiseFloorDb ?? estimateFloor(message.binsDb),
    marks: [],
    lastT: message.t,
    frameTimes: [],
  };
}

function shiftRows(history: BandHistory, rows: number): void {
  const { grid, width } = history;
  if (rows >= HISTORY_ROWS) {
    grid.fill(Number.NaN);
    return;
  }
  grid.copyWithin(rows * width, 0, (HISTORY_ROWS - rows) * width);
  grid.fill(Number.NaN, 0, rows * width);
}

export function resample(history: Pick<BandHistory, "centerHz" | "spanHz" | "width">, message: Pick<SpectrumRelayMessage, "centerHz" | "spanHz" | "binsDb">): Float32Array {
  const columns = new Float32Array(history.width).fill(Number.NaN);
  const bandLow = history.centerHz - history.spanHz / 2;
  const messageLow = message.centerHz - message.spanHz / 2;
  const count = message.binsDb.length;
  if (count === 0) return columns;
  const columnOf = (freq: number) => Math.floor(((freq - bandLow) / history.spanHz) * history.width);
  for (let index = 0; index < count; index += 1) {
    const value = message.binsDb[index]!;
    const column = columnOf(messageLow + ((index + 0.5) / count) * message.spanHz);
    if (column < 0 || column >= history.width || !Number.isFinite(value)) continue;
    const previous = columns[column]!;
    columns[column] = Number.isNaN(previous) ? value : Math.max(previous, value);
  }
  const first = Math.max(0, columnOf(messageLow));
  const last = Math.min(history.width - 1, columnOf(messageLow + message.spanHz));
  for (let column = first; column <= last; column += 1) {
    if (!Number.isNaN(columns[column]!)) continue;
    const freq = bandLow + ((column + 0.5) / history.width) * history.spanHz;
    const bin = Math.max(0, Math.min(count - 1, Math.floor(((freq - messageLow) / message.spanHz) * count)));
    columns[column] = message.binsDb[bin]!;
  }
  return columns;
}

export class SpectrumBank {
  private readonly histories = new Map<string, BandHistory>();

  push(message: SpectrumRelayMessage): BandHistory {
    const key = spectrumKey(message);
    let history = this.histories.get(key);
    const [low, high] = messageRange(message);
    const isOutside = history && (low < history.centerHz - history.spanHz / 2 - 1 || high > history.centerHz + history.spanHz / 2 + 1);
    if (!history || isOutside) {
      const range = bandRange(message);
      history = emptyHistory(message, history ? [Math.min(range[0], history.centerHz - history.spanHz / 2), Math.max(range[1], history.centerHz + history.spanHz / 2)] : range);
      this.histories.set(key, history);
    }
    const rowT = Math.floor(message.t / ROW_MS) * ROW_MS;
    if (rowT > history.rowT) {
      shiftRows(history, Math.round((rowT - history.rowT) / ROW_MS));
      history.rowT = rowT;
    }
    const isCurrentRow = rowT === history.rowT;
    const floor = message.noiseFloorDb ?? estimateFloor(message.binsDb);
    history.floorDb = history.floorDb * 0.8 + floor * 0.2;
    const columns = resample(history, message);
    for (let index = 0; index < history.width; index += 1) {
      const value = columns[index]!;
      if (Number.isNaN(value)) continue;
      history.latest[index] = value;
      if (value > history.peak[index]!) history.peak[index] = value;
      if (isCurrentRow) {
        const previous = history.grid[index]!;
        history.grid[index] = Number.isNaN(previous) ? value : Math.max(previous, value);
      }
    }
    if (message.marks) history.marks = [...history.marks.filter((mark) => mark.freqHz < low || mark.freqHz > high), ...message.marks];
    history.lastT = Math.max(history.lastT, message.t);
    history.frameTimes = [...history.frameTimes.filter((t) => message.t - t < 5000), message.t];
    return history;
  }

  bandsOf(nodeId: string): BandHistory[] {
    return [...this.histories.values()].filter((history) => history.nodeId === nodeId).sort((a, b) => a.centerHz - b.centerHz);
  }

  nodeIds(): string[] {
    return [...new Set([...this.histories.values()].map((history) => history.nodeId))];
  }

  clearPeaks(nodeId: string): void {
    for (const history of this.bandsOf(nodeId)) history.peak.fill(-Infinity);
  }
}

export function frameRate(history: BandHistory): number {
  const times = history.frameTimes;
  if (times.length < 2) return 0;
  return ((times.length - 1) * 1000) / Math.max(1, times[times.length - 1]! - times[0]!);
}

export function binAt(history: Pick<BandHistory, "width">, fraction: number): number {
  return Math.max(0, Math.min(history.width - 1, Math.round(fraction * (history.width - 1))));
}

export function freqAt(history: Pick<BandHistory, "centerHz" | "spanHz">, fraction: number): number {
  return history.centerHz - history.spanHz / 2 + fraction * history.spanHz;
}

export function fractionOf(history: Pick<BandHistory, "centerHz" | "spanHz">, freqHz: number): number {
  return (freqHz - (history.centerHz - history.spanHz / 2)) / history.spanHz;
}

export function gridValue(history: BandHistory, row: number, bin: number): number {
  return history.grid[row * history.width + bin] ?? Number.NaN;
}

export const HOLD_ROWS = 30;

export function heldGrid(history: BandHistory, holdRows = HOLD_ROWS, target = new Float32Array(history.grid.length)): Float32Array {
  const { width } = history;
  const rows = Math.floor(history.grid.length / width);
  for (let bin = 0; bin < width; bin += 1) {
    let carried = Number.NaN;
    let age = holdRows + 1;
    for (let row = rows - 1; row >= 0; row -= 1) {
      const index = row * width + bin;
      const value = history.grid[index]!;
      if (Number.isNaN(value)) {
        age += 1;
        target[index] = age <= holdRows ? carried : Number.NaN;
      } else {
        carried = value;
        age = 0;
        target[index] = value;
      }
    }
  }
  return target;
}
