import type { StyleSpecification, LayerSpecification, SourceSpecification } from "maplibre-gl";
import type { Basemap, Version } from "../state/appState.ts";
import { paletteFor, type MapPalette } from "./palette.ts";

export const TERRARIUM_URL = "https://elevation-tiles-prod.s3.amazonaws.com/terrarium/{z}/{x}/{y}.png";
export const GLYPHS_URL = "https://demotiles.maplibre.org/font/{fontstack}/{range}.pbf";
export const CONTOUR_FONT = ["Noto Sans Regular"];

const IGN_WMTS = "https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&STYLE=normal&TILEMATRIXSET=PM&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}";
const PLAN_IGN_URL = `${IGN_WMTS}&LAYER=GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2&FORMAT=image/png`;
const ORTHO_URL = `${IGN_WMTS}&LAYER=ORTHOIMAGERY.ORTHOPHOTOS&FORMAT=image/jpeg`;
const OPENTOPOMAP_URL = "https://tile.opentopomap.org/{z}/{x}/{y}.png";

export const BASEMAP_LABELS: Record<Basemap, string> = {
  tactique: "Tactique",
  "plan-ign": "Plan IGN",
  ortho: "Photo IGN",
  opentopomap: "OpenTopoMap",
};

export type ContourUrls = { demUrl: string; contourUrl: string };

function rasterSource(url: string, attribution: string, maxzoom: number): SourceSpecification {
  return { type: "raster", tiles: [url], tileSize: 256, maxzoom, attribution };
}

function backgroundLayer(palette: MapPalette): LayerSpecification {
  return { id: "papier", type: "background", paint: { "background-color": palette.paper } };
}

function planUnderlay(version: Version): LayerSpecification {
  const isNight = version === "nuit";
  return {
    id: "plan-fond",
    type: "raster",
    source: "plan",
    paint: {
      "raster-saturation": -1,
      "raster-contrast": isNight ? 0 : -0.1,
      "raster-opacity": isNight ? 0.22 : 0.16,
      "raster-brightness-min": isNight ? 0.25 : 0,
      "raster-brightness-max": isNight ? 0 : 1,
    },
  };
}

function hillshade(palette: MapPalette, version: Version): LayerSpecification {
  return {
    id: "ombrage",
    type: "hillshade",
    source: "dem",
    paint: {
      "hillshade-shadow-color": palette.shadow,
      "hillshade-highlight-color": palette.highlight,
      "hillshade-accent-color": palette.shadow,
      "hillshade-exaggeration": version === "nuit" ? 0.18 : 0.14,
    },
  };
}

function contourLayers(palette: MapPalette, version: Version): LayerSpecification[] {
  const weight = 0.7;
  return [
    {
      id: "courbes",
      type: "line",
      source: "courbes",
      "source-layer": "contours",
      paint: {
        "line-color": ["match", ["get", "level"], 1, palette.contourIndex, palette.contour],
        "line-width": ["interpolate", ["linear"], ["zoom"], 12, ["match", ["get", "level"], 1, 1 * weight, 0.5 * weight], 16, ["match", ["get", "level"], 1, 1.8 * weight, 0.9 * weight]],
        "line-opacity": 1,
      },
    },
    {
      id: "courbes-cotes",
      type: "symbol",
      source: "courbes",
      "source-layer": "contours",
      filter: [">", ["get", "level"], 0],
      layout: {
        "symbol-placement": "line",
        "text-field": ["concat", ["number-format", ["get", "ele"], {}], ""],
        "text-font": CONTOUR_FONT,
        "text-size": 9,
        "text-padding": 40,
      },
      paint: {
        "text-color": palette.contourIndex,
        "text-halo-color": palette.paper,
        "text-halo-width": 1.5,
      },
    },
  ];
}

function overlayRaster(basemap: Basemap, version: Version): LayerSpecification[] {
  if (basemap === "tactique") return [planUnderlay(version)];
  const dim = version === "nuit";
  return [
    {
      id: "fond-raster",
      type: "raster",
      source: basemap === "plan-ign" ? "plan" : basemap === "ortho" ? "ortho" : "otm",
      paint: {
        "raster-brightness-max": dim ? 0.35 : 1,
        "raster-saturation": dim ? -0.6 : -0.15,
        "raster-opacity": 1,
      },
    },
  ];
}

export function buildStyle(version: Version, basemap: Basemap, contours: ContourUrls): StyleSpecification {
  const palette = paletteFor(version);
  const showContours = basemap === "tactique" || basemap === "ortho";
  const layers: LayerSpecification[] = [backgroundLayer(palette), ...overlayRaster(basemap, version)];
  if (basemap === "tactique") layers.push(hillshade(palette, version));
  if (showContours) layers.push(...contourLayers(palette, version));
  return {
    version: 8,
    glyphs: GLYPHS_URL,
    sources: {
      plan: rasterSource(PLAN_IGN_URL, "Plan IGN v2, Géoplateforme", 19),
      ortho: rasterSource(ORTHO_URL, "Photographies IGN, Géoplateforme", 19),
      otm: rasterSource(OPENTOPOMAP_URL, "OpenTopoMap (CC-BY-SA), données OSM", 17),
      dem: { type: "raster-dem", tiles: [contours.demUrl], tileSize: 256, encoding: "terrarium", maxzoom: 13 },
      courbes: { type: "vector", tiles: [contours.contourUrl], maxzoom: 15 },
    },
    layers,
  };
}
