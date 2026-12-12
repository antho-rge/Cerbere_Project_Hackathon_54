import { base64ToBytes } from "../../shared/codec.ts";
import { fromLocal, makeLocalFrame } from "../../shared/geo.ts";
import type { HeatmapGrid } from "../../shared/protocol.ts";
import { confidenceOf, massThresholds, shade } from "./probability.ts";

export type Corners = [[number, number], [number, number], [number, number], [number, number]];

const UPSCALE = 6;

export function heatmapCorners(grid: HeatmapGrid): Corners {
  const frame = makeLocalFrame(grid.originLat, grid.originLon);
  const width = grid.cols * grid.cellM;
  const height = grid.rows * grid.cellM;
  const nw = fromLocal(frame, 0, height);
  const ne = fromLocal(frame, width, height);
  const se = fromLocal(frame, width, 0);
  const sw = fromLocal(frame, 0, 0);
  return [
    [nw.lon, nw.lat],
    [ne.lon, ne.lat],
    [se.lon, se.lat],
    [sw.lon, sw.lat],
  ];
}

function parseHex(color: string): [number, number, number] {
  const value = Number.parseInt(color.slice(1), 16);
  return [(value >> 16) & 255, (value >> 8) & 255, value & 255];
}

export function renderHeatmap(grid: HeatmapGrid, color: string, paperColor: string): string | null {
  const bytes = base64ToBytes(grid.valuesB64);
  if (bytes.length < grid.cols * grid.rows) return null;
  const source = document.createElement("canvas");
  source.width = grid.cols;
  source.height = grid.rows;
  const sourceContext = source.getContext("2d");
  if (!sourceContext) return null;
  const raw = sourceContext.createImageData(grid.cols, grid.rows);
  for (let row = 0; row < grid.rows; row += 1) {
    const canvasRow = grid.rows - 1 - row;
    for (let col = 0; col < grid.cols; col += 1) {
      const value = bytes[row * grid.cols + col] ?? 0;
      const offset = (canvasRow * grid.cols + col) * 4;
      raw.data[offset] = value;
      raw.data[offset + 1] = value;
      raw.data[offset + 2] = value;
      raw.data[offset + 3] = 255;
    }
  }
  sourceContext.putImageData(raw, 0, 0);
  const target = document.createElement("canvas");
  target.width = grid.cols * UPSCALE;
  target.height = grid.rows * UPSCALE;
  const context = target.getContext("2d");
  if (!context) return null;
  context.imageSmoothingEnabled = true;
  context.imageSmoothingQuality = "high";
  context.filter = `blur(${UPSCALE * 0.6}px)`;
  context.drawImage(source, 0, 0, target.width, target.height);
  context.filter = "none";
  const image = context.getImageData(0, 0, target.width, target.height);
  const pixelCount = target.width * target.height;
  const values = new Uint8Array(pixelCount);
  for (let index = 0; index < pixelCount; index += 1) values[index] = image.data[index * 4] ?? 0;
  const thresholds = massThresholds(values);
  if (!thresholds) return null;
  const threat = parseHex(color);
  const low = shade(0.3, parseHex(paperColor), threat);
  const bands = new Uint8Array(pixelCount);
  let outerCells = 0;
  for (let index = 0; index < pixelCount; index += 1) {
    const value = values[index]!;
    bands[index] = value >= thresholds.inner ? 2 : value >= thresholds.outer ? 1 : 0;
    if (bands[index]! > 0) outerCells += 1;
  }
  const confidence = confidenceOf(thresholds, pixelCount, outerCells);
  const span = Math.max(1, thresholds.peak - thresholds.outer);
  for (let y = 0; y < target.height; y += 1) {
    for (let x = 0; x < target.width; x += 1) {
      const index = y * target.width + x;
      const band = bands[index]!;
      const offset = index * 4;
      if (band === 0) {
        image.data[offset + 3] = 0;
        continue;
      }
      const level = (values[index]! - thresholds.outer) / span;
      const [r, g, b] = shade(level, low, threat);
      image.data[offset] = r;
      image.data[offset + 1] = g;
      image.data[offset + 2] = b;
      image.data[offset + 3] = Math.round((36 + 104 * Math.min(1, level)) * confidence);
    }
  }
  context.putImageData(image, 0, 0);
  return target.toDataURL("image/png");
}
