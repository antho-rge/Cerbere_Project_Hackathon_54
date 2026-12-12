import { azimuthOfLocal } from "../../shared/geo.ts";

export type MotionTuning = { accelerationSigma: number; resetDistanceM: number; resetSigmas: number; minSpeedMs: number; speedSigmas: number };

export const DEFAULT_MOTION_TUNING: MotionTuning = { accelerationSigma: 1, resetDistanceM: 250, resetSigmas: 4, minSpeedMs: 0.8, speedSigmas: 2 };

const CEP50_TO_SIGMA = 1 / 1.1774;
const INITIAL_SPEED_SIGMA_MS = 10;
const MIN_POSITION_SIGMA_M = 3;

export type Motion = { x: number; y: number; speedMs: number | null; courseDeg: number | null; positionSigmaM: number };

type Matrix4 = number[];

export class MotionFilter {
  private state: number[] | null = null;
  private covariance: Matrix4 = [];
  private lastT = 0;
  private readonly tuning: MotionTuning;

  constructor(tuning: MotionTuning = DEFAULT_MOTION_TUNING) {
    this.tuning = tuning;
  }

  get isStarted(): boolean {
    return this.state !== null;
  }

  update(t: number, x: number, y: number, cep50M: number): Motion {
    const measurementSigma = Math.max(MIN_POSITION_SIGMA_M, cep50M * CEP50_TO_SIGMA);
    if (!this.state || t <= this.lastT) {
      if (!this.state) this.start(t, x, y, measurementSigma);
      return this.motion();
    }
    this.predict((t - this.lastT) / 1000);
    this.lastT = t;
    const innovationX = x - this.state[0]!;
    const innovationY = y - this.state[1]!;
    const spreadX = this.covariance[0]! + measurementSigma ** 2;
    const spreadY = this.covariance[5]! + measurementSigma ** 2;
    const distance = Math.hypot(innovationX, innovationY);
    const normalized = Math.hypot(innovationX / Math.sqrt(spreadX), innovationY / Math.sqrt(spreadY));
    if (distance > this.tuning.resetDistanceM && normalized > this.tuning.resetSigmas) {
      this.start(t, x, y, measurementSigma);
      return this.motion();
    }
    this.correct(innovationX, innovationY, measurementSigma ** 2);
    return this.motion();
  }

  reset(): void {
    this.state = null;
  }

  private start(t: number, x: number, y: number, sigma: number): void {
    this.state = [x, y, 0, 0];
    const p = sigma ** 2;
    const v = INITIAL_SPEED_SIGMA_MS ** 2;
    this.covariance = [p, 0, 0, 0, 0, p, 0, 0, 0, 0, v, 0, 0, 0, 0, v];
    this.lastT = t;
  }

  private predict(dt: number): void {
    const state = this.state!;
    state[0] = state[0]! + state[2]! * dt;
    state[1] = state[1]! + state[3]! * dt;
    const p = this.covariance;
    const q = this.tuning.accelerationSigma ** 2;
    for (const axis of [0, 1]) {
      const pos = axis * 5;
      const vel = axis * 5 + 10;
      const cross = axis === 0 ? 2 : 7;
      const crossT = axis === 0 ? 8 : 13;
      const pxx = p[pos]! + dt * (p[cross]! + p[crossT]!) + dt * dt * p[vel]! + (q * dt ** 4) / 4;
      const pxv = p[cross]! + dt * p[vel]! + (q * dt ** 3) / 2;
      const pvv = p[vel]! + q * dt * dt;
      p[pos] = pxx;
      p[cross] = pxv;
      p[crossT] = pxv;
      p[vel] = pvv;
    }
  }

  private correct(innovationX: number, innovationY: number, r: number): void {
    const state = this.state!;
    const p = this.covariance;
    const axes: [number, number, number, number, number][] = [
      [0, 2, 0, 2, innovationX],
      [1, 3, 5, 7, innovationY],
    ];
    for (const [posIndex, velIndex, pp, pv, innovation] of axes) {
      const vv = velIndex === 2 ? 10 : 15;
      const pvT = velIndex === 2 ? 8 : 13;
      const s = p[pp]! + r;
      const gainPos = p[pp]! / s;
      const gainVel = p[pv]! / s;
      state[posIndex] = state[posIndex]! + gainPos * innovation;
      state[velIndex] = state[velIndex]! + gainVel * innovation;
      const newPp = (1 - gainPos) * p[pp]!;
      const newPv = (1 - gainPos) * p[pv]!;
      const newVv = p[vv]! - gainVel * p[pv]!;
      p[pp] = newPp;
      p[pv] = newPv;
      p[pvT] = newPv;
      p[vv] = newVv;
    }
  }

  private motion(): Motion {
    const [x = 0, y = 0, vx = 0, vy = 0] = this.state!;
    const speed = Math.hypot(vx, vy);
    const speedSigma = Math.sqrt((this.covariance[10]! + this.covariance[15]!) / 2);
    const isMoving = speed >= this.tuning.minSpeedMs && speed >= this.tuning.speedSigmas * speedSigma;
    return {
      x,
      y,
      speedMs: isMoving ? Math.round(speed * 10) / 10 : null,
      courseDeg: isMoving ? Math.round(azimuthOfLocal(vx, vy)) : null,
      positionSigmaM: Math.sqrt((this.covariance[0]! + this.covariance[5]!) / 2),
    };
  }
}
