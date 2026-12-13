export type PingMessage = { type: "ping"; t0: number };

export type PongMessage = { type: "pong"; t0: number; t1: number; t2: number };

export type ExchangeTimes = { t0: number; t1: number; t2: number; t3: number };

export type SyncSample = ExchangeTimes & { offsetMs: number; delayMs: number };

export type ClockEstimate = {
  offsetMs: number;
  referenceMs: number;
  driftPpm: number;
  delayMs: number;
  errorBoundMs: number;
  delayJitterMs: number;
  offsetJitterMs: number;
  sampleCount: number;
  usedCount: number;
};

export type ClockSyncOptions = {
  windowSize: number;
  windowMs: number;
  delayToleranceMs: number;
  maxDelayMs: number;
  maxDriftPpm: number;
  minDriftSpanFraction: number;
};

export const defaultClockSyncOptions: ClockSyncOptions = {
  windowSize: 64,
  windowMs: 30_000,
  delayToleranceMs: 2,
  maxDelayMs: 2_000,
  maxDriftPpm: 500,
  minDriftSpanFraction: 0.25,
};

export function measureExchange(times: ExchangeTimes): SyncSample {
  const offsetMs = (times.t1 - times.t0 + (times.t2 - times.t3)) / 2;
  const delayMs = times.t3 - times.t0 - (times.t2 - times.t1);
  return { ...times, offsetMs, delayMs };
}

export class ClockSync {
  private readonly options: ClockSyncOptions;
  private samples: SyncSample[] = [];
  private latest: ClockEstimate | null = null;

  constructor(options: Partial<ClockSyncOptions> = {}) {
    this.options = { ...defaultClockSyncOptions, ...options };
  }

  makePing(localNowMs: number): PingMessage {
    return { type: "ping", t0: localNowMs };
  }

  onPong(pong: PongMessage, localNowMs: number): SyncSample | null {
    const sample = measureExchange({ t0: pong.t0, t1: pong.t1, t2: pong.t2, t3: localNowMs });
    if (sample.delayMs < 0 || sample.delayMs > this.options.maxDelayMs) return null;
    this.samples.push(sample);
    this.prune(localNowMs);
    this.latest = this.compute();
    return sample;
  }

  estimate(): ClockEstimate | null {
    return this.latest;
  }

  offsetAt(localMs: number): number {
    if (!this.latest) return 0;
    return this.latest.offsetMs + this.latest.driftPpm * 1e-6 * (localMs - this.latest.referenceMs);
  }

  toServerTime(localMs: number): number {
    return localMs + this.offsetAt(localMs);
  }

  reset(): void {
    this.samples = [];
    this.latest = null;
  }

  private prune(localNowMs: number): void {
    const oldest = localNowMs - this.options.windowMs;
    this.samples = this.samples.filter((sample) => sample.t3 >= oldest).slice(-this.options.windowSize);
  }

  private compute(): ClockEstimate | null {
    if (this.samples.length === 0) return null;
    const minDelay = Math.min(...this.samples.map((sample) => sample.delayMs));
    const used = this.samples.filter((sample) => sample.delayMs <= minDelay + this.options.delayToleranceMs);
    const maxUsedDelay = Math.max(...used.map((sample) => sample.delayMs));
    const referenceMs = this.samples[this.samples.length - 1]!.t3;
    const drift = this.fitDrift(used, referenceMs);
    const offsetMs = drift ? drift.offsetAtReferenceMs : median(used.map((sample) => sample.offsetMs));
    return {
      offsetMs,
      referenceMs,
      driftPpm: drift ? drift.slope * 1e6 : 0,
      delayMs: minDelay,
      errorBoundMs: maxUsedDelay / 2,
      delayJitterMs: standardDeviation(this.samples.map((sample) => sample.delayMs)),
      offsetJitterMs: standardDeviation(this.samples.map((sample) => sample.offsetMs)),
      sampleCount: this.samples.length,
      usedCount: used.length,
    };
  }

  private fitDrift(used: SyncSample[], referenceMs: number): { slope: number; offsetAtReferenceMs: number } | null {
    if (used.length < 3) return null;
    const times = used.map((sample) => sample.t3);
    const span = Math.max(...times) - Math.min(...times);
    if (span < this.options.windowMs * this.options.minDriftSpanFraction) return null;
    const fit = linearFit(times.map((time) => time - referenceMs), used.map((sample) => sample.offsetMs));
    if (Math.abs(fit.slope * 1e6) > this.options.maxDriftPpm) return null;
    return { slope: fit.slope, offsetAtReferenceMs: fit.intercept };
  }
}

export type PingSchedule = { burstCount: number; burstIntervalMs: number; intervalMs: number };

export const defaultPingSchedule: PingSchedule = { burstCount: 8, burstIntervalMs: 100, intervalMs: 1_000 };

export function schedulePings(sendPing: () => void, schedule: PingSchedule = defaultPingSchedule): () => void {
  let sent = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const tick = () => {
    sendPing();
    sent += 1;
    timer = setTimeout(tick, sent < schedule.burstCount ? schedule.burstIntervalMs : schedule.intervalMs);
  };
  tick();
  return () => clearTimeout(timer);
}

function linearFit(xs: number[], ys: number[]): { slope: number; intercept: number } {
  const meanX = xs.reduce((sum, value) => sum + value, 0) / xs.length;
  const meanY = ys.reduce((sum, value) => sum + value, 0) / ys.length;
  const covariance = xs.reduce((sum, x, index) => sum + (x - meanX) * (ys[index]! - meanY), 0);
  const variance = xs.reduce((sum, x) => sum + (x - meanX) ** 2, 0);
  const slope = variance === 0 ? 0 : covariance / variance;
  return { slope, intercept: meanY - slope * meanX };
}

function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 === 1 ? sorted[middle]! : (sorted[middle - 1]! + sorted[middle]!) / 2;
}

function standardDeviation(values: number[]): number {
  if (values.length < 2) return 0;
  const mean = values.reduce((sum, value) => sum + value, 0) / values.length;
  const variance = values.reduce((sum, value) => sum + (value - mean) ** 2, 0) / (values.length - 1);
  return Math.sqrt(variance);
}
