import type { Feature } from "geojson";
import { base64ToBytes } from "../../shared/codec.ts";
import { fromLocal, makeLocalFrame } from "../../shared/geo.ts";
import type { CredibleRegions, HeatmapGrid } from "../../shared/protocol.ts";
import { feature } from "./geometry.ts";
import { massThresholds } from "./probability.ts";

export type Segment = [number, number, number, number];

type Point = [number, number];

const EDGES: Record<number, [number, number][]> = {
  1: [[3, 0]],
  2: [[0, 1]],
  3: [[3, 1]],
  4: [[1, 2]],
  5: [[3, 2], [0, 1]],
  6: [[0, 2]],
  7: [[3, 2]],
  8: [[2, 3]],
  9: [[2, 0]],
  10: [[2, 1], [0, 3]],
  11: [[2, 1]],
  12: [[1, 3]],
  13: [[1, 0]],
  14: [[0, 3]],
};

function crossing(level: number, a: number, b: number): number {
  return a === b ? 0.5 : (level - a) / (b - a);
}

export function contourSegments(values: ArrayLike<number>, cols: number, rows: number, level: number): Segment[] {
  const segments: Segment[] = [];
  const at = (col: number, row: number) => values[row * cols + col] ?? 0;
  for (let row = 0; row < rows - 1; row += 1) {
    for (let col = 0; col < cols - 1; col += 1) {
      const sw = at(col, row);
      const se = at(col + 1, row);
      const ne = at(col + 1, row + 1);
      const nw = at(col, row + 1);
      const index = (sw >= level ? 1 : 0) | (se >= level ? 2 : 0) | (ne >= level ? 4 : 0) | (nw >= level ? 8 : 0);
      const pairs = EDGES[index];
      if (!pairs) continue;
      const edgePoint = (edge: number): Point => {
        switch (edge) {
          case 0:
            return [col + crossing(level, sw, se), row];
          case 1:
            return [col + 1, row + crossing(level, se, ne)];
          case 2:
            return [col + crossing(level, nw, ne), row + 1];
          default:
            return [col, row + crossing(level, sw, nw)];
        }
      };
      for (const [from, to] of pairs) {
        const [x1, y1] = edgePoint(from);
        const [x2, y2] = edgePoint(to);
        segments.push([x1, y1, x2, y2]);
      }
    }
  }
  return segments;
}

export function probabilityContours(grid: HeatmapGrid): Feature[] {
  const bytes = base64ToBytes(grid.valuesB64);
  if (bytes.length < grid.cols * grid.rows) return [];
  const thresholds = massThresholds(bytes);
  if (!thresholds) return [];
  const frame = makeLocalFrame(grid.originLat, grid.originLon);
  const toLonLat = (x: number, y: number): [number, number] => {
    const point = fromLocal(frame, (x + 0.5) * grid.cellM, (y + 0.5) * grid.cellM);
    return [point.lon, point.lat];
  };
  return (
    [
      [thresholds.inner, "region-50"],
      [thresholds.outer, "region-90"],
    ] as const
  ).flatMap(([level, role]) => {
    const segments = contourSegments(bytes, grid.cols, grid.rows, level - 0.5);
    if (segments.length === 0) return [];
    return [feature({ type: "MultiLineString", coordinates: segments.map(([x1, y1, x2, y2]) => [toLonLat(x1, y1), toLonLat(x2, y2)]) }, { role })];
  });
}

export function regionContours(regions: CredibleRegions | undefined): Feature[] {
  if (!regions) return [];
  return (
    [
      [regions.p50, "region-50"],
      [regions.p90, "region-90"],
    ] as const
  ).flatMap(([rings, role]) => {
    const lines = (rings ?? []).filter((ring) => ring.length >= 3).map((ring) => [...ring, ring[0]!]);
    return lines.length > 0 ? [feature({ type: "MultiLineString", coordinates: lines }, { role })] : [];
  });
}
