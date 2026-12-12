import { cellCenter, type GridSpec } from "./likelihood.ts";

export type LocalRing = { x: number; y: number }[];

export const MAX_RINGS_PER_LEVEL = 6;
const MIN_RING_POINTS = 4;
export const MAX_RING_POINTS = 96;

type Point = { x: number; y: number };
type Segment = [Point, Point];

export function densityThreshold(probabilities: Float64Array, share: number): number {
  const sorted = Float64Array.from(probabilities).sort().reverse();
  let cumulative = 0;
  for (const value of sorted) {
    cumulative += value;
    if (cumulative >= share) return value;
  }
  return sorted.at(-1) ?? 0;
}

export function credibleRings(grid: GridSpec, probabilities: Float64Array, share: number): LocalRing[] {
  const threshold = densityThreshold(probabilities, share);
  if (!(threshold > 0)) return [];
  const segments = contourSegments(grid, probabilities, threshold);
  return chainRings(segments)
    .filter((ring) => ring.length >= MIN_RING_POINTS)
    .sort((a, b) => Math.abs(signedArea(b)) - Math.abs(signedArea(a)))
    .slice(0, MAX_RINGS_PER_LEVEL)
    .map(decimate);
}

function decimate(ring: LocalRing): LocalRing {
  if (ring.length <= MAX_RING_POINTS) return ring;
  const step = ring.length / MAX_RING_POINTS;
  const kept = Array.from({ length: MAX_RING_POINTS }, (_, index) => ring[Math.floor(index * step)]!);
  return [...kept, kept[0]!];
}

function valueAt(grid: GridSpec, probabilities: Float64Array, col: number, row: number): number {
  if (col < 0 || row < 0 || col >= grid.cols || row >= grid.rows) return 0;
  return probabilities[row * grid.cols + col]!;
}

function contourSegments(grid: GridSpec, probabilities: Float64Array, threshold: number): Segment[] {
  const segments: Segment[] = [];
  for (let row = -1; row < grid.rows; row += 1) {
    for (let col = -1; col < grid.cols; col += 1) {
      const corners = [
        { col, row },
        { col: col + 1, row },
        { col: col + 1, row: row + 1 },
        { col, row: row + 1 },
      ].map((corner) => ({ ...cellCenter(grid, corner.col, corner.row), value: valueAt(grid, probabilities, corner.col, corner.row) }));
      const crossings: Point[] = [];
      for (let edge = 0; edge < 4; edge += 1) {
        const a = corners[edge]!;
        const b = corners[(edge + 1) % 4]!;
        if (a.value >= threshold === b.value >= threshold) continue;
        const share = (threshold - a.value) / (b.value - a.value);
        crossings.push({ x: a.x + share * (b.x - a.x), y: a.y + share * (b.y - a.y) });
      }
      if (crossings.length === 2) segments.push([crossings[0]!, crossings[1]!]);
      if (crossings.length === 4) {
        segments.push([crossings[0]!, crossings[1]!]);
        segments.push([crossings[2]!, crossings[3]!]);
      }
    }
  }
  return segments;
}

function keyOf(point: Point): string {
  return `${point.x.toFixed(3)}:${point.y.toFixed(3)}`;
}

function chainRings(segments: Segment[]): LocalRing[] {
  const byPoint = new Map<string, number[]>();
  segments.forEach((segment, index) => {
    for (const point of segment) {
      const key = keyOf(point);
      const list = byPoint.get(key) ?? [];
      list.push(index);
      byPoint.set(key, list);
    }
  });
  const used = new Uint8Array(segments.length);
  const rings: LocalRing[] = [];
  for (let start = 0; start < segments.length; start += 1) {
    if (used[start]) continue;
    used[start] = 1;
    const ring: Point[] = [segments[start]![0], segments[start]![1]];
    let current = segments[start]![1];
    for (;;) {
      const next = (byPoint.get(keyOf(current)) ?? []).find((index) => !used[index]);
      if (next === undefined) break;
      used[next] = 1;
      const [a, b] = segments[next]!;
      current = keyOf(a) === keyOf(current) ? b : a;
      ring.push(current);
    }
    rings.push(ring);
  }
  return rings;
}

function signedArea(ring: LocalRing): number {
  let area = 0;
  for (let index = 0; index < ring.length; index += 1) {
    const a = ring[index]!;
    const b = ring[(index + 1) % ring.length]!;
    area += a.x * b.y - b.x * a.y;
  }
  return area / 2;
}
