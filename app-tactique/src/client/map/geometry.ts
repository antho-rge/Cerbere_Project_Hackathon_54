import type { Feature, FeatureCollection, Geometry, LineString, Polygon, Position } from "geojson";
import { DEG, destination, fromLocal, makeLocalFrame } from "../../shared/geo.ts";

export type Props = Record<string, string | number | boolean | null>;

export function circleRing(lat: number, lon: number, radiusM: number, steps = 48): Position[] {
  const ring: Position[] = [];
  for (let index = 0; index <= steps; index += 1) {
    const point = destination(lat, lon, (360 * index) / steps, radiusM);
    ring.push([point.lon, point.lat]);
  }
  return ring;
}

export function circlePolygon(lat: number, lon: number, radiusM: number, steps = 48): Polygon {
  return { type: "Polygon", coordinates: [circleRing(lat, lon, radiusM, steps)] };
}

export function annulusPolygon(lat: number, lon: number, innerM: number, outerM: number, steps = 72): Polygon {
  const outer = circleRing(lat, lon, outerM, steps);
  if (innerM <= 0) return { type: "Polygon", coordinates: [outer] };
  return { type: "Polygon", coordinates: [outer, circleRing(lat, lon, innerM, steps).reverse()] };
}

export function arcLine(lat: number, lon: number, radiusM: number, azimuthDeg: number, halfWidthDeg: number): LineString {
  if (halfWidthDeg >= 180) return { type: "LineString", coordinates: circleRing(lat, lon, radiusM, 72) };
  const steps = Math.max(4, Math.ceil(halfWidthDeg / 3));
  const coordinates: Position[] = [];
  for (let index = 0; index <= steps; index += 1) {
    const point = destination(lat, lon, azimuthDeg - halfWidthDeg + (2 * halfWidthDeg * index) / steps, radiusM);
    coordinates.push([point.lon, point.lat]);
  }
  return { type: "LineString", coordinates };
}

export function wedgePolygon(lat: number, lon: number, azimuthDeg: number, halfWidthDeg: number, lengthM: number, innerM = 0): Polygon {
  const steps = Math.max(4, Math.ceil(halfWidthDeg / 3));
  const outer: Position[] = [];
  for (let index = 0; index <= steps; index += 1) {
    const angle = azimuthDeg - halfWidthDeg + (2 * halfWidthDeg * index) / steps;
    const point = destination(lat, lon, angle, lengthM);
    outer.push([point.lon, point.lat]);
  }
  const inner: Position[] = [];
  if (innerM > 0) {
    for (let index = steps; index >= 0; index -= 1) {
      const angle = azimuthDeg - halfWidthDeg + (2 * halfWidthDeg * index) / steps;
      const point = destination(lat, lon, angle, innerM);
      inner.push([point.lon, point.lat]);
    }
  } else {
    inner.push([lon, lat]);
  }
  const ring = [...inner, ...outer];
  ring.push(ring[0]!);
  return { type: "Polygon", coordinates: [ring] };
}

export function polarPolygon(lat: number, lon: number, azimuthDeg: number, radiusAtM: (offBoresightDeg: number) => number, steps = 72): Polygon {
  const ring: Position[] = [];
  for (let index = 0; index <= steps; index += 1) {
    const offsetDeg = (360 * index) / steps - 180;
    const point = destination(lat, lon, azimuthDeg + offsetDeg, radiusAtM(Math.abs(offsetDeg)));
    ring.push([point.lon, point.lat]);
  }
  return { type: "Polygon", coordinates: [ring] };
}

export function ellipsePolygon(lat: number, lon: number, semiMajorM: number, semiMinorM: number, azimuthDeg: number, steps = 64): Polygon {
  const frame = makeLocalFrame(lat, lon);
  const theta = azimuthDeg * DEG;
  const ring: Position[] = [];
  for (let index = 0; index <= steps; index += 1) {
    const t = (2 * Math.PI * index) / steps;
    const along = semiMajorM * Math.cos(t);
    const across = semiMinorM * Math.sin(t);
    const x = along * Math.sin(theta) + across * Math.cos(theta);
    const y = along * Math.cos(theta) - across * Math.sin(theta);
    const point = fromLocal(frame, x, y);
    ring.push([point.lon, point.lat]);
  }
  return { type: "Polygon", coordinates: [ring] };
}

export function rayLine(lat: number, lon: number, azimuthDeg: number, lengthM: number): Geometry {
  const end = destination(lat, lon, azimuthDeg, lengthM);
  return { type: "LineString", coordinates: [[lon, lat], [end.lon, end.lat]] };
}

export function feature(geometry: Geometry, properties: Props = {}): Feature {
  return { type: "Feature", geometry, properties };
}

export function collection(features: Feature[]): FeatureCollection {
  return { type: "FeatureCollection", features };
}

export const EMPTY_COLLECTION: FeatureCollection = collection([]);
