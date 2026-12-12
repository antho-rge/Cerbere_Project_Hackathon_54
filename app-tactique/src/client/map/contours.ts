import mlcontour from "maplibre-contour";
import * as maplibregl from "maplibre-gl";
import { TERRARIUM_URL, type ContourUrls } from "./style.ts";

let shared: ContourUrls | null = null;

export function setupContours(): ContourUrls {
  if (shared) return shared;
  const demSource = new mlcontour.DemSource({ url: TERRARIUM_URL, encoding: "terrarium", maxzoom: 13, worker: true, cacheSize: 120, timeoutMs: 30_000 });
  demSource.setupMaplibre(maplibregl);
  shared = {
    demUrl: demSource.sharedDemProtocolUrl,
    contourUrl: demSource.contourProtocolUrl({
      multiplier: 1,
      thresholds: { 11: [50, 250], 12: [20, 100], 13: [10, 50], 14: [5, 25], 15: [5, 25] },
      elevationKey: "ele",
      levelKey: "level",
      contourLayer: "contours",
      overzoom: 1,
    }),
  };
  return shared;
}
