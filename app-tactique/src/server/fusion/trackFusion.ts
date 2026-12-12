import { bytesToBase64 } from "../../shared/codec.ts";
import { fromLocal, makeLocalFrame, toLocal, type LocalFrame } from "../../shared/geo.ts";
import type { FusionParams, HeatmapGrid, TrackEstimate } from "../../shared/protocol.ts";
import {
  computeLogLikelihood,
  hasEnoughObservations,
  type BearingObservation,
  type GridSpec,
  type RangeObservation,
  type RssObservation,
  type TxPowerPrior,
} from "./likelihood.ts";
import { credibleRings } from "./credibleRegions.ts";
import { GridPosterior, gaussianPrior } from "./posterior.ts";

export const DEFAULT_FUSION_PARAMS: FusionParams = {
  pathLossExponent: 2.5,
  shadowingSigmaDb: 6,
  bearingSigmaFloorDeg: 8,
  forgetting: 0.01,
  rssTemperature: 0.15,
  useRss: true,
  useBearings: true,
  useRanges: true,
  maxSpeedMs: 15,
  assumedAltM: 40,
  cellM: 10,
};

const GRID_MARGIN_M = 500;
const MIN_GRID_SIZE_M = 1_200;
const MAX_CELLS_PER_SIDE = 121;
const TRAIL_LENGTH = 40;
const MULTIMODAL_LOCAL_SHARE = 0.6;
const PRIOR_MIN_RADIUS_M = 600;
const PRIOR_SPREAD_FACTOR = 2;

export type GeoRssObservation = Omit<RssObservation, "x" | "y"> & { lat: number; lon: number };
export type GeoBearingObservation = Omit<BearingObservation, "x" | "y"> & { lat: number; lon: number };
export type GeoRangeObservation = Omit<RangeObservation, "x" | "y"> & { lat: number; lon: number };

export type FusionOutput = { estimate: TrackEstimate | null; heatmap: HeatmapGrid | null; trail: [number, number][] };

export class TrackFusion {
  private frame: LocalFrame | null = null;
  private posterior: GridPosterior | null = null;
  private lastStepAt: number | null = null;
  private requestedCellM = 0;
  private trail: [number, number][] = [];
  private latest: FusionOutput = { estimate: null, heatmap: null, trail: [] };
  private isInformed = false;
  private lastInputs = { rss: 0, bearings: 0, ranges: 0 };

  step(
    now: number,
    rss: GeoRssObservation[],
    bearings: GeoBearingObservation[],
    params: FusionParams,
    txPrior: TxPowerPrior | null = null,
    ranges: GeoRangeObservation[] = [],
  ): FusionOutput {
    const anchors = [...rss, ...bearings, ...ranges];
    if (anchors.length === 0) return this.latest;
    if (!this.frame || !this.posterior || this.needsRegrid(anchors, params)) this.buildGrid(anchors, params);
    const frame = this.frame!;
    const posterior = this.posterior!;
    const dtS = this.lastStepAt === null ? 1 : Math.min(10, (now - this.lastStepAt) / 1000);
    this.lastStepAt = now;
    posterior.predict(params.maxSpeedMs * dtS, params.forgetting);
    const localRss = params.useRss ? rss.map((observation) => ({ ...observation, ...toLocal(frame, observation.lat, observation.lon) })) : [];
    const localBearings = params.useBearings
      ? bearings.map((observation) => ({ ...observation, ...toLocal(frame, observation.lat, observation.lon) }))
      : [];
    const localRanges = (params.useRanges !== false ? ranges : []).map((observation) => ({ ...observation, ...toLocal(frame, observation.lat, observation.lon) }));
    const hasInformation = hasEnoughObservations(localRss, localBearings, params.useRss ? txPrior : null, localRanges.length);
    if (hasInformation) {
      this.isInformed = true;
      this.lastInputs = { rss: localRss.filter((observation) => observation.isDetected).length, bearings: localBearings.length, ranges: localRanges.length };
      const logLikelihood = computeLogLikelihood(posterior.grid, localRss, localBearings, {
        pathLossExponent: params.pathLossExponent,
        shadowingSigmaDb: params.shadowingSigmaDb,
        assumedAltM: params.assumedAltM,
        bearingSigmaFloorDeg: params.bearingSigmaFloorDeg,
        txPrior,
      }, localRanges);
      posterior.update(logLikelihood, params.rssTemperature);
    }
    this.latest = this.isInformed ? this.describe(frame, posterior, hasInformation) : this.latest;
    return this.latest;
  }

  output(): FusionOutput {
    return this.latest;
  }

  credibleLevelAt(lat: number, lon: number): number | null {
    if (!this.frame || !this.posterior || !this.isInformed) return null;
    const local = toLocal(this.frame, lat, lon);
    return this.posterior.credibleLevelAt(local.x, local.y);
  }

  reset(): void {
    this.frame = null;
    this.posterior = null;
    this.lastStepAt = null;
    this.trail = [];
    this.isInformed = false;
    this.latest = { estimate: null, heatmap: null, trail: [] };
  }

  private describe(frame: LocalFrame, posterior: GridPosterior, hasInformation: boolean): FusionOutput {
    const summary = posterior.summarize();
    const center = fromLocal(frame, summary.meanX, summary.meanY);
    const peak = fromLocal(frame, summary.peakX, summary.peakY);
    const isMultimodal = summary.localShare < MULTIMODAL_LOCAL_SHARE;
    if (hasInformation) {
      this.trail.push([round6(center.lon), round6(center.lat)]);
      if (this.trail.length > TRAIL_LENGTH) this.trail.shift();
    }
    const southWest = fromLocal(frame, posterior.grid.originX, posterior.grid.originY);
    const toLonLat = (ring: { x: number; y: number }[]): [number, number][] =>
      ring.map((point) => {
        const position = fromLocal(frame, point.x, point.y);
        return [round6(position.lon), round6(position.lat)];
      });
    return {
      estimate: {
        lat: center.lat,
        lon: center.lon,
        cep50M: Math.round(summary.cep50M),
        cep90M: Math.round(summary.cep90M),
        ellipse: {
          majorM: Math.round(summary.ellipse.majorM),
          minorM: Math.round(summary.ellipse.minorM),
          angleDeg: Math.round(summary.ellipse.angleDeg),
        },
        peakLat: peak.lat,
        peakLon: peak.lon,
        isMultimodal,
        inputs: { ...this.lastInputs },
        regions: {
          p50: credibleRings(posterior.grid, posterior.values, 0.5).map(toLonLat),
          p90: credibleRings(posterior.grid, posterior.values, 0.9).map(toLonLat),
        },
      },
      heatmap: {
        originLat: southWest.lat,
        originLon: southWest.lon,
        cellM: posterior.grid.cellM,
        cols: posterior.grid.cols,
        rows: posterior.grid.rows,
        valuesB64: bytesToBase64(posterior.toBytes()),
      },
      trail: [...this.trail],
    };
  }

  private needsRegrid(anchors: { lat: number; lon: number }[], params: FusionParams): boolean {
    const posterior = this.posterior!;
    if (this.requestedCellM !== params.cellM) return true;
    const frame = this.frame!;
    const grid = posterior.grid;
    return anchors.some((anchor) => {
      const local = toLocal(frame, anchor.lat, anchor.lon);
      const insideX = local.x > grid.originX + 100 && local.x < grid.originX + grid.cols * grid.cellM - 100;
      const insideY = local.y > grid.originY + 100 && local.y < grid.originY + grid.rows * grid.cellM - 100;
      return !(insideX && insideY);
    });
  }

  private buildGrid(anchors: { lat: number; lon: number }[], params: FusionParams): void {
    const lats = anchors.map((anchor) => anchor.lat);
    const lons = anchors.map((anchor) => anchor.lon);
    const centerLat = (Math.min(...lats) + Math.max(...lats)) / 2;
    const centerLon = (Math.min(...lons) + Math.max(...lons)) / 2;
    const frame = makeLocalFrame(centerLat, centerLon);
    const extents = anchors.map((anchor) => toLocal(frame, anchor.lat, anchor.lon));
    const halfWidth = Math.max(MIN_GRID_SIZE_M / 2, ...extents.map((point) => Math.abs(point.x) + GRID_MARGIN_M));
    const halfHeight = Math.max(MIN_GRID_SIZE_M / 2, ...extents.map((point) => Math.abs(point.y) + GRID_MARGIN_M));
    const cellM = Math.max(params.cellM, (2 * Math.max(halfWidth, halfHeight)) / MAX_CELLS_PER_SIDE);
    const grid: GridSpec = {
      originX: -halfWidth,
      originY: -halfHeight,
      cellM,
      cols: Math.ceil((2 * halfWidth) / cellM),
      rows: Math.ceil((2 * halfHeight) / cellM),
    };
    this.frame = frame;
    this.requestedCellM = params.cellM;
    const centroid = extents.reduce((sum, point) => ({ x: sum.x + point.x / extents.length, y: sum.y + point.y / extents.length }), { x: 0, y: 0 });
    const spread = Math.max(...extents.map((point) => Math.hypot(point.x - centroid.x, point.y - centroid.y)));
    const priorRadius = Math.max(PRIOR_MIN_RADIUS_M, PRIOR_SPREAD_FACTOR * spread);
    this.posterior = new GridPosterior(grid, gaussianPrior(grid, centroid.x, centroid.y, priorRadius));
    this.lastStepAt = null;
    this.isInformed = false;
  }
}

function round6(value: number): number {
  return Math.round(value * 1e6) / 1e6;
}
