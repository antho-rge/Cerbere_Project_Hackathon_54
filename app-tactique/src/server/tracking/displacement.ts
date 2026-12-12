import { azimuthOfLocal } from "../../shared/geo.ts";

export const DISPLACEMENT_WINDOW_MS = 20_000;
export const DISPLACEMENT_MIN_SPAN_MS = 12_000;
export const DISPLACEMENT_MIN_M = 30;

type Fix = { t: number; x: number; y: number };

export type Displacement = { speedMs: number | null; courseDeg: number | null };

export class DisplacementWindow {
  private fixes: Fix[] = [];

  add(t: number, x: number, y: number): void {
    this.fixes.push({ t, x, y });
    this.fixes = this.fixes.filter((fix) => t - fix.t <= DISPLACEMENT_WINDOW_MS);
  }

  clear(): void {
    this.fixes = [];
  }

  measure(uncertaintyM: number): Displacement {
    const first = this.fixes[0];
    const last = this.fixes.at(-1);
    if (!first || !last || last.t - first.t < DISPLACEMENT_MIN_SPAN_MS) return { speedMs: null, courseDeg: null };
    const dx = last.x - first.x;
    const dy = last.y - first.y;
    const moved = Math.hypot(dx, dy);
    if (moved < Math.max(DISPLACEMENT_MIN_M, uncertaintyM)) return { speedMs: null, courseDeg: null };
    const seconds = (last.t - first.t) / 1000;
    return { speedMs: Math.round((moved / seconds) * 10) / 10, courseDeg: Math.round(azimuthOfLocal(dx, dy)) };
  }
}
