import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource, LayerSpecification, Map as MlMap } from "maplibre-gl";
import type { FeatureCollection } from "geojson";
import type { Basemap, Version } from "../state/appState.ts";
import { setupContours } from "./contours.ts";
import { EMPTY_COLLECTION } from "./geometry.ts";
import { buildStyle } from "./style.ts";

export const DEFAULT_CENTER: [number, number] = [6.1844, 48.6921];
const WORKER_URL = "/vendor/maplibre-gl-worker.mjs";

type MapErrorEvent = { error?: Error; sourceId?: string; tile?: unknown };

export type OverlayLayer = LayerSpecification & { source: string };

export type Overlay = {
  sources: string[];
  layers: (version: Version) => OverlayLayer[];
};

let isWorkerSet = false;

export class MapView {
  readonly map: MlMap;
  private version: Version;
  private basemap: Basemap;
  private readonly overlays: Overlay[] = [];
  private readonly data = new Map<string, FeatureCollection>();
  private readonly images = new Map<string, { url: string; coordinates: [[number, number], [number, number], [number, number], [number, number]] }>();
  private readonly styleListeners = new Set<() => void>();
  private isStyleReady = false;
  private tileErrorCount = 0;
  private readonly troubleListeners = new Set<(isTrouble: boolean) => void>();

  constructor(container: HTMLElement, version: Version, basemap: Basemap, options: { interactive?: boolean } = {}) {
    if (!isWorkerSet) {
      maplibregl.setWorkerUrl(new URL(WORKER_URL, location.href).href);
      isWorkerSet = true;
    }
    this.version = version;
    this.basemap = basemap;
    this.map = new maplibregl.Map({
      container,
      style: buildStyle(version, basemap, setupContours()),
      center: DEFAULT_CENTER,
      zoom: 15,
      maxZoom: 19,
      attributionControl: { compact: true },
      interactive: options.interactive ?? true,
      pitchWithRotate: false,
      dragRotate: true,
      fadeDuration: 0,
    });
    this.map.touchZoomRotate.disableRotation();
    this.map.on("error", (event) => this.handleError(event as unknown as MapErrorEvent));
    this.map.on("style.load", () => {
      this.isStyleReady = true;
      this.installOverlays();
    });
  }

  onTileTrouble(listener: (isTrouble: boolean) => void): void {
    this.troubleListeners.add(listener);
  }

  private handleError(event: MapErrorEvent): void {
    const isTileError = event.sourceId !== undefined || event.tile !== undefined || /tile|DEM|Failed to fetch|NetworkError|AJAXError/i.test(event.error?.message ?? "");
    if (!isTileError) {
      console.warn("Carte :", event.error?.message ?? event);
      return;
    }
    this.tileErrorCount += 1;
    for (const listener of this.troubleListeners) listener(true);
  }

  addOverlay(overlay: Overlay): void {
    this.overlays.push(overlay);
    if (this.isStyleReady) this.installOverlay(overlay);
  }

  onStyleReady(listener: () => void): void {
    this.styleListeners.add(listener);
  }

  setLook(version: Version, basemap: Basemap): void {
    if (version === this.version && basemap === this.basemap) return;
    this.version = version;
    this.basemap = basemap;
    this.isStyleReady = false;
    this.map.setStyle(buildStyle(version, basemap, setupContours()), { diff: false });
  }

  currentVersion(): Version {
    return this.version;
  }

  setData(sourceId: string, data: FeatureCollection): void {
    this.data.set(sourceId, data);
    const source = this.map.getSource(sourceId) as GeoJSONSource | undefined;
    source?.setData(data);
  }

  setImage(sourceId: string, url: string | null, coordinates?: [[number, number], [number, number], [number, number], [number, number]]): void {
    if (!url || !coordinates) {
      this.images.delete(sourceId);
      if (this.map.getLayer(`${sourceId}-couche`)) this.map.setLayoutProperty(`${sourceId}-couche`, "visibility", "none");
      return;
    }
    this.images.set(sourceId, { url, coordinates });
    this.applyImage(sourceId);
  }

  private applyImage(sourceId: string): void {
    const image = this.images.get(sourceId);
    if (!image || !this.isStyleReady) return;
    const existing = this.map.getSource(sourceId) as maplibregl.ImageSource | undefined;
    if (existing) {
      existing.updateImage({ url: image.url, coordinates: image.coordinates });
    } else {
      this.map.addSource(sourceId, { type: "image", url: image.url, coordinates: image.coordinates });
    }
    const layerId = `${sourceId}-couche`;
    if (!this.map.getLayer(layerId)) {
      const before = this.map.getLayer("pistes-ellipse-fond") ? "pistes-ellipse-fond" : undefined;
      this.map.addLayer(
        { id: layerId, type: "raster", source: sourceId, paint: { "raster-opacity": 0.6, "raster-resampling": "linear", "raster-fade-duration": 0 } },
        before,
      );
    }
    this.map.setLayoutProperty(layerId, "visibility", "visible");
  }

  private installOverlays(): void {
    for (const overlay of this.overlays) this.installOverlay(overlay);
    for (const sourceId of this.images.keys()) this.applyImage(sourceId);
    for (const listener of this.styleListeners) listener();
  }

  private installOverlay(overlay: Overlay): void {
    for (const sourceId of overlay.sources) {
      if (!this.map.getSource(sourceId)) this.map.addSource(sourceId, { type: "geojson", data: this.data.get(sourceId) ?? EMPTY_COLLECTION });
    }
    for (const layer of overlay.layers(this.version)) {
      if (!this.map.getLayer(layer.id)) this.map.addLayer(layer);
    }
  }

  setLayerVisible(layerId: string, isVisible: boolean): void {
    if (this.map.getLayer(layerId)) this.map.setLayoutProperty(layerId, "visibility", isVisible ? "visible" : "none");
  }
}
