import { distanceM } from "../../shared/geo.ts";

export const TRAIL_STEP_M = 5;
export const TRAIL_MAX_POINTS = 150;

export function extendTrail(trail: [number, number][], lat: number, lon: number, stepM = TRAIL_STEP_M, maxPoints = TRAIL_MAX_POINTS): boolean {
  const last = trail.at(-1);
  if (last && distanceM(last[1], last[0], lat, lon) < stepM) return false;
  trail.push([round6(lon), round6(lat)]);
  if (trail.length > maxPoints) trail.splice(0, trail.length - maxPoints);
  return true;
}

function round6(value: number): number {
  return Math.round(value * 1e6) / 1e6;
}
