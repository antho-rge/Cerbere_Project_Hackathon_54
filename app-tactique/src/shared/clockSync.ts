import type { PongMessage } from "./protocol.ts";

const WINDOW_SIZE = 32;
const DELAY_TOLERANCE_MS = 3;
const MAX_DELAY_MS = 3_000;

export type ClockSample = { offsetMs: number; delayMs: number; atLocalMs: number };
export type ClockEstimate = { offsetMs: number; delayMs: number; sampleCount: number };

export function measurePong(pong: PongMessage, receivedLocalMs: number): ClockSample {
  const delayMs = receivedLocalMs - pong.t0 - (pong.t2 - pong.t1);
  const offsetMs = (pong.t1 - pong.t0 + (pong.t2 - receivedLocalMs)) / 2;
  return { offsetMs, delayMs, atLocalMs: receivedLocalMs };
}

export class ClockSync {
  private samples: ClockSample[] = [];
  private current: ClockEstimate | null = null;

  addPong(pong: PongMessage, receivedLocalMs: number): ClockEstimate | null {
    const sample = measurePong(pong, receivedLocalMs);
    if (sample.delayMs < 0 || sample.delayMs > MAX_DELAY_MS) return this.current;
    this.samples = [...this.samples, sample].slice(-WINDOW_SIZE);
    const minDelay = Math.min(...this.samples.map((entry) => entry.delayMs));
    const best = this.samples.filter((entry) => entry.delayMs <= minDelay + DELAY_TOLERANCE_MS);
    this.current = { offsetMs: median(best.map((entry) => entry.offsetMs)), delayMs: minDelay, sampleCount: this.samples.length };
    return this.current;
  }

  estimate(): ClockEstimate | null {
    return this.current;
  }

  toServerTime(localMs: number): number {
    return localMs + (this.current?.offsetMs ?? 0);
  }
}

function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 === 1 ? sorted[middle]! : (sorted[middle - 1]! + sorted[middle]!) / 2;
}
