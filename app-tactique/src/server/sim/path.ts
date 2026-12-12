import { azimuthOfLocal, fromLocal, makeLocalFrame, toLocal } from "../../shared/geo.ts";
import type { LatLon } from "../../shared/protocol.ts";

export type PathPoint = { lat: number; lon: number; headingDeg: number };

export function pathLengthM(path: LatLon[]): number {
  if (path.length < 2) return 0;
  const frame = makeLocalFrame(path[0]!.lat, path[0]!.lon);
  let total = 0;
  for (let index = 1; index < path.length; index += 1) {
    const a = toLocal(frame, path[index - 1]!.lat, path[index - 1]!.lon);
    const b = toLocal(frame, path[index]!.lat, path[index]!.lon);
    total += Math.hypot(b.x - a.x, b.y - a.y);
  }
  return total;
}

export function pointAlongPingPong(path: LatLon[], travelledM: number): PathPoint | null {
  if (path.length < 2) return null;
  const length = pathLengthM(path);
  if (length <= 0) return { lat: path[0]!.lat, lon: path[0]!.lon, headingDeg: 0 };
  const cycle = travelledM % (2 * length);
  const isReturning = cycle > length;
  const along = isReturning ? 2 * length - cycle : cycle;
  const frame = makeLocalFrame(path[0]!.lat, path[0]!.lon);
  let remaining = along;
  for (let index = 1; index < path.length; index += 1) {
    const a = toLocal(frame, path[index - 1]!.lat, path[index - 1]!.lon);
    const b = toLocal(frame, path[index]!.lat, path[index]!.lon);
    const segment = Math.hypot(b.x - a.x, b.y - a.y);
    if (remaining <= segment || index === path.length - 1) {
      const share = segment > 0 ? Math.min(1, remaining / segment) : 0;
      const position = fromLocal(frame, a.x + share * (b.x - a.x), a.y + share * (b.y - a.y));
      const forward = azimuthOfLocal(b.x - a.x, b.y - a.y);
      return { ...position, headingDeg: isReturning ? (forward + 180) % 360 : forward };
    }
    remaining -= segment;
  }
  return null;
}

export function toLonLatPairs(path: LatLon[]): [number, number][] {
  return path.map((point) => [round6(point.lon), round6(point.lat)]);
}

export function round6(value: number): number {
  return Math.round(value * 1e6) / 1e6;
}
