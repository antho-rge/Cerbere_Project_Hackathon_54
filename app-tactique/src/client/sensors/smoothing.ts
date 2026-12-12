import { normalize360 } from "./orientationMath.ts";

const DEG = Math.PI / 180;

export class AngleSmoother {
  private sin = 0;
  private cos = 0;
  private hasValue = false;
  private readonly weight: number;

  constructor(weight: number) {
    this.weight = weight;
  }

  push(angleDeg: number): number {
    const s = Math.sin(angleDeg * DEG);
    const c = Math.cos(angleDeg * DEG);
    if (!this.hasValue) {
      this.sin = s;
      this.cos = c;
      this.hasValue = true;
    } else {
      this.sin += this.weight * (s - this.sin);
      this.cos += this.weight * (c - this.cos);
    }
    return this.value();
  }

  value(): number {
    return normalize360(Math.atan2(this.sin, this.cos) / DEG);
  }

  spreadDeg(): number {
    const resultant = Math.min(1, Math.hypot(this.sin, this.cos));
    return resultant <= 0 ? 180 : Math.sqrt(-2 * Math.log(resultant)) / DEG;
  }
}

export class ScalarSmoother {
  private current: number | null = null;
  private readonly weight: number;

  constructor(weight: number) {
    this.weight = weight;
  }

  push(value: number): number {
    this.current = this.current === null ? value : this.current + this.weight * (value - this.current);
    return this.current;
  }
}

export function smoothingWeight(level: number): number {
  return [1, 0.5, 0.25, 0.12, 0.06][Math.max(0, Math.min(4, Math.round(level)))] ?? 0.25;
}
