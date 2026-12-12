import type { Feature } from "geojson";
import type { SimEmitterState, TrackState } from "../../shared/protocol.ts";
import type { AppState, AppStore, RenderMode } from "../state/appState.ts";
import { mapFocus } from "../state/appState.ts";
import { LABEL_CLASS } from "./labelDeclutter.ts";
import { formatDistance } from "../ui/format.ts";
import { emitterSymbol, threatSymbol } from "../ui/symbols.ts";
import { destination } from "../../shared/geo.ts";
import { circlePolygon, collection, ellipsePolygon, feature, wedgePolygon } from "./geometry.ts";
import { heatmapCorners, renderHeatmap } from "./heatmapImage.ts";
import { probabilityContours, regionContours } from "./probabilityContours.ts";
import type { MapView, Overlay } from "./mapView.ts";
import { MarkerSet } from "./markerSet.ts";
import { paletteFor } from "./palette.ts";
import { isPrecise, isUnresolved, precisionOf, precisionText, trackTitle } from "./trackPrecision.ts";

const SOURCE = "pistes-geo";
const HEATMAP_SOURCE = "pistes-heatmap";
const BEAM_LENGTH_M = 1500;
const HEATMAP_INTERVAL_MS = 500;

export { isPrecise } from "./trackPrecision.ts";

export const tracksOverlay: Overlay = {
  sources: [SOURCE],
  layers: (version) => {
    const palette = paletteFor(version);
    const threat = palette.threat;
    return [
      {
        id: "pistes-ellipse-fond",
        type: "fill",
        source: SOURCE,
        filter: ["==", ["get", "role"], "zone"],
        paint: { "fill-color": threat, "fill-opacity": version === "nuit" ? 0.07 : 0.05 },
      },
      {
        id: "pistes-faisceau",
        type: "fill",
        source: SOURCE,
        filter: ["==", ["get", "role"], "faisceau"],
        paint: { "fill-color": threat, "fill-opacity": ["interpolate", ["linear"], ["get", "age"], 0, version === "nuit" ? 0.11 : 0.075, 20000, 0.02] },
      },
      {
        id: "pistes-faisceau-bord",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "faisceau"],
        paint: { "line-color": threat, "line-width": 0.75, "line-opacity": ["interpolate", ["linear"], ["get", "age"], 0, 0.45, 20000, 0.12] },
      },
      {
        id: "pistes-faisceau-axe",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "faisceau-axe"],
        paint: { "line-color": threat, "line-width": 1, "line-dasharray": [6, 4], "line-opacity": 0.5 },
      },
      {
        id: "pistes-ellipse",
        type: "line",
        source: SOURCE,
        filter: ["in", ["get", "role"], ["literal", ["ellipse", "zone"]]],
        paint: { "line-color": threat, "line-width": 1.25 },
      },
      {
        id: "pistes-zone-contour",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "zone-contour"],
        paint: { "line-color": threat, "line-width": 1, "line-dasharray": [4, 3], "line-opacity": 0.5 },
      },
      {
        id: "pistes-cep50",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "cep50"],
        paint: { "line-color": threat, "line-width": 1, "line-dasharray": [3, 3], "line-opacity": 0.75 },
      },
      {
        id: "pistes-region-90",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "region-90"],
        layout: { "line-join": "round", "line-cap": "round" },
        paint: { "line-color": threat, "line-width": 1, "line-opacity": 0.6, "line-dasharray": [3, 2] },
      },
      {
        id: "pistes-region-50",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "region-50"],
        layout: { "line-join": "round", "line-cap": "round" },
        paint: { "line-color": threat, "line-width": 1.75, "line-opacity": 0.95 },
      },
      {
        id: "pistes-zone-autre",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "zone-autre"],
        paint: { "line-color": threat, "line-width": 0.75, "line-dasharray": [2, 3], "line-opacity": 0.3 },
      },
      {
        id: "pistes-traine",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "traine"],
        layout: { "line-cap": "round", "line-join": "round" },
        paint: {
          "line-color": threat,
          "line-width": ["case", ["get", "isFocus"], 2, 1.25],
          "line-opacity": ["*", ["get", "fraicheur"], ["case", ["get", "isFocus"], 0.9, 0.22]],
        },
      },
      {
        id: "pistes-vecteur",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "vecteur"],
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": threat, "line-width": ["case", ["get", "isFocus"], 1.75, 1.25], "line-opacity": ["case", ["get", "isFocus"], 0.95, 0.45] },
      },
      {
        id: "pistes-erreur",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "erreur"],
        paint: { "line-color": palette.ink, "line-width": 1, "line-dasharray": [1, 2] },
      },
    ];
  },
};

type ThreatData = { track: TrackState; isSelected: boolean; isInView: boolean; isDimmed: boolean };
type TruthData = { emitter: SimEmitterState; errorM: number | null };

export type TracksOptions = {
  onSelectTrack: (track: TrackState) => void;
  canDragEmitter: () => boolean;
  onDragEmitter: (emitter: SimEmitterState, lat: number, lon: number) => void;
  onSelectEmitter: (emitter: SimEmitterState) => void;
};

export class TracksLayer {
  private readonly threats: MarkerSet<ThreatData>;
  private readonly truths: MarkerSet<TruthData>;
  private lastHeatmapKey = "";
  private contourKey = "";
  private contourCache: Feature[] = [];
  private lastHeatmapAt = 0;
  private pendingHeatmap: ReturnType<typeof setTimeout> | null = null;

  constructor(private readonly view: MapView, private readonly store: AppStore, options: TracksOptions) {
    view.addOverlay(tracksOverlay);
    view.onStyleReady(() => {
      this.lastHeatmapKey = "";
      this.render(store.get());
    });
    this.threats = new MarkerSet<ThreatData>(view.map, {
      create: () => document.createElement("div"),
      update: updateThreatElement,
      position: ({ track }) => (track.estimate ? [track.estimate.lon, track.estimate.lat] : null),
      onClick: ({ track }) => options.onSelectTrack(track),
    });
    this.truths = new MarkerSet<TruthData>(view.map, {
      create: ({ emitter }) => createTruthElement(emitter),
      update: updateTruthElement,
      position: ({ emitter }) => [emitter.lon, emitter.lat],
      draggable: () => options.canDragEmitter(),
      onDragEnd: ({ emitter }, lngLat) => options.onDragEmitter(emitter, lngLat.lat, lngLat.lng),
      onClick: ({ emitter }) => options.onSelectEmitter(emitter),
    });
    store.subscribe((state, previous) => {
      if (state.server !== previous.server || state.settings !== previous.settings || state.selectedTrackId !== previous.selectedTrackId || state.selectedDroneId !== previous.selectedDroneId) {
        this.render(state);
      }
    });
  }

  private render(state: AppState): void {
    const mode = state.settings.render;
    const allTracks = (state.server?.tracks ?? []).filter((track) => track.status !== "lost");
    const features: Feature[] = [];
    const focusId = mapFocus(state).trackId;
    for (const track of allTracks) features.push(...motionFeatures(track, track.trackId === focusId), ...trackFeatures(track, mode, state, track.trackId === focusId));
    features.push(...this.contoursFor(allTracks.find((track) => track.trackId === focusId) ?? null, mode));
    this.view.setData(SOURCE, collection(features));
    this.renderHeatmap(state, allTracks, mode);
    this.threats.sync(
      allTracks
        .filter((track) => track.estimate)
        .map((track) => ({ id: track.trackId, data: { track, isSelected: track.trackId === state.selectedTrackId, isInView: track.trackId === focusId, isDimmed: focusId !== null && track.trackId !== focusId } })),
    );
    const emitters = state.settings.showTruth ? state.server?.sim?.emitters ?? [] : [];
    this.truths.sync(
      emitters.map((emitter) => ({
        id: emitter.emitterId,
        data: { emitter, errorM: allTracks.find((track) => track.truthEmitterId === emitter.emitterId)?.errorM ?? null },
      })),
    );
  }

  private contoursFor(track: TrackState | null, mode: RenderMode): Feature[] {
    if (mode !== "heatmap" && mode !== "combine") return [];
    const fromServer = regionContours(track?.estimate?.regions);
    if (fromServer.length > 0) return fromServer;
    const grid = track?.heatmap ?? null;
    if (!grid) return [];
    const key = `${track!.trackId}:${grid.valuesB64.length}:${grid.valuesB64.slice(0, 40)}:${grid.valuesB64.slice(-40)}:${grid.originLat}:${grid.originLon}`;
    if (key !== this.contourKey) {
      this.contourKey = key;
      this.contourCache = probabilityContours(grid);
    }
    return this.contourCache;
  }

  private renderHeatmap(state: AppState, allTracks: TrackState[], mode: RenderMode): void {
    const showHeatmap = mode === "heatmap" || mode === "combine";
    const focusId = mapFocus(state).trackId;
    const target = allTracks.find((track) => track.trackId === focusId && track.heatmap) ?? null;
    const grid = showHeatmap ? target?.heatmap ?? null : null;
    const key = grid ? `${grid.valuesB64.length}:${grid.valuesB64.slice(0, 40)}:${grid.valuesB64.slice(-40)}:${grid.originLat}:${this.view.currentVersion()}` : "";
    if (key === this.lastHeatmapKey) return;
    const waitMs = HEATMAP_INTERVAL_MS - (performance.now() - this.lastHeatmapAt);
    if (grid && this.lastHeatmapKey !== "" && waitMs > 0) {
      if (!this.pendingHeatmap) {
        this.pendingHeatmap = setTimeout(() => {
          this.pendingHeatmap = null;
          const current = this.store.get();
          this.renderHeatmap(current, (current.server?.tracks ?? []).filter((track) => track.status !== "lost"), current.settings.render);
        }, waitMs);
      }
      return;
    }
    this.lastHeatmapKey = key;
    this.lastHeatmapAt = performance.now();
    if (!grid) {
      this.view.setImage(HEATMAP_SOURCE, null);
      return;
    }
    const palette = paletteFor(this.view.currentVersion());
    const url = renderHeatmap(grid, palette.threat, palette.paper);
    this.view.setImage(HEATMAP_SOURCE, url, heatmapCorners(grid));
  }
}

function trackFeatures(track: TrackState, mode: RenderMode, state: AppState, isPrimary: boolean): Feature[] {
  const features: Feature[] = [];
  if (!isPrimary) {
    const other = track.estimate && !isUnresolved(track) ? [feature(circlePolygon(track.estimate.lat, track.estimate.lon, track.estimate.cep90M), { role: "zone-autre" })] : [];
    return [...other, ...truthFeatures(track, state)];
  }
  const estimate = track.estimate;
  const precise = isPrecise(track);
  const wantsEllipse = mode === "ellipse" || mode === "combine";
  const wantsPoint = mode === "point" || mode === "combine";
  const wantsBeams = mode === "faisceaux" || mode === "combine";
  const hasSurface = (mode === "heatmap" || mode === "combine") && track.heatmap !== null;
  if (estimate && !isUnresolved(track) && !(mode === "heatmap" && hasSurface) && (wantsEllipse || (wantsPoint && !precise) || mode === "heatmap")) {
    if (!precise) {
      features.push(feature(circlePolygon(estimate.lat, estimate.lon, estimate.cep90M), { role: "zone" }));
    } else if (wantsEllipse && estimate.ellipse) {
      features.push(feature(ellipsePolygon(estimate.lat, estimate.lon, estimate.ellipse.majorM, estimate.ellipse.minorM, estimate.ellipse.angleDeg), { role: "ellipse" }));
    } else if (wantsEllipse) {
      features.push(feature(circlePolygon(estimate.lat, estimate.lon, estimate.cep90M), { role: "ellipse" }));
    }
    if (wantsEllipse) features.push(feature(circlePolygon(estimate.lat, estimate.lon, estimate.cep50M), { role: "cep50" }));
  }
  if (wantsBeams) {
    for (const ray of track.bearings ?? []) {
      features.push(feature(wedgePolygon(ray.lat, ray.lon, ray.azimuthDeg, Math.max(2, ray.sigmaDeg), BEAM_LENGTH_M), { role: "faisceau", age: ray.ageMs }));
      features.push(feature(wedgePolygon(ray.lat, ray.lon, ray.azimuthDeg, 0.01, BEAM_LENGTH_M), { role: "faisceau-axe" }));
    }
  }
  return [...features, ...truthFeatures(track, state)];
}

const VECTOR_SECONDS = 20;
const OTHER_TRAIL_POINTS = 12;
const SMOOTHING = 2;

function smoothTrail(trail: [number, number][]): [number, number][] {
  if (trail.length < 4) return trail;
  return trail.map((_, index) => {
    const from = Math.max(0, index - SMOOTHING);
    const to = Math.min(trail.length - 1, index + SMOOTHING);
    let lon = 0;
    let lat = 0;
    for (let cursor = from; cursor <= to; cursor += 1) {
      lon += trail[cursor]![0];
      lat += trail[cursor]![1];
    }
    const count = to - from + 1;
    return [lon / count, lat / count];
  });
}

function motionFeatures(track: TrackState, isFocus: boolean): Feature[] {
  const features: Feature[] = [];
  const trail = smoothTrail(isFocus ? track.trail ?? [] : (track.trail ?? []).slice(-OTHER_TRAIL_POINTS));
  if (trail.length > 1) {
    const segments = trail.length - 1;
    for (let index = 0; index < segments; index += 1) {
      const fraicheur = 0.15 + 0.85 * ((index + 1) / segments);
      features.push(feature({ type: "LineString", coordinates: [trail[index]!, trail[index + 1]!] }, { role: "traine", fraicheur, isFocus }));
    }
  }
  const estimate = track.estimate;
  const speed = track.speedMs;
  const course = track.courseDeg;
  if (estimate && speed !== null && speed !== undefined && speed >= 0.5 && course !== null && course !== undefined && Number.isFinite(course)) {
    const lengthM = Math.max(25, Math.min(400, speed * VECTOR_SECONDS));
    const tip = destination(estimate.lat, estimate.lon, course, lengthM);
    const barbM = Math.min(40, lengthM * 0.3);
    const left = destination(tip.lat, tip.lon, course + 150, barbM);
    const right = destination(tip.lat, tip.lon, course - 150, barbM);
    features.push(feature({ type: "LineString", coordinates: [[estimate.lon, estimate.lat], [tip.lon, tip.lat]] }, { role: "vecteur", isFocus }));
    features.push(feature({ type: "LineString", coordinates: [[left.lon, left.lat], [tip.lon, tip.lat], [right.lon, right.lat]] }, { role: "vecteur", isFocus }));
  }
  return features;
}

function shortMotion(track: TrackState): string {
  const speed = track.speedMs;
  if (speed === null || speed === undefined || !Number.isFinite(speed) || speed < 0.5) return "";
  const course = track.courseDeg;
  const speedText = `${speed < 10 ? speed.toFixed(1).replace(".", ",") : Math.round(speed)} m/s`;
  return course !== null && course !== undefined && Number.isFinite(course) ? `${speedText} ${String(Math.round(((course % 360) + 360) % 360)).padStart(3, "0")}°` : speedText;
}

function truthFeatures(track: TrackState, state: AppState): Feature[] {
  const estimate = track.estimate;
  if (!state.settings.showTruth || !estimate || !track.truthEmitterId) return [];
  const emitter = state.server?.sim?.emitters.find((item) => item.emitterId === track.truthEmitterId);
  return emitter ? [feature({ type: "LineString", coordinates: [[estimate.lon, estimate.lat], [emitter.lon, emitter.lat]] }, { role: "erreur" })] : [];
}

function updateThreatElement(element: HTMLElement, data: ThreatData): void {
  const { track } = data;
  const precision = precisionOf(track);
  if (element.dataset.cle !== precision) {
    element.dataset.cle = precision;
    element.classList.add("menace");
    element.replaceChildren(threatSymbol(precision));
    element.insertAdjacentHTML("beforeend", `<div class="menace-etiquette ${LABEL_CLASS}"><b></b><span></span><small></small></div>`);
  }
  element.classList.toggle("choisi", data.isSelected);
  element.classList.toggle("en-vue", data.isInView);
  element.classList.toggle("attenue", data.isDimmed && !data.isSelected);
  element.classList.toggle("candidate", track.status === "candidate");
  element.classList.toggle("annoncee", track.positionSource === "annoncée");
  element.dataset.precision = precision;
  const title = trackTitle(track);
  const detail = precisionText(track);
  const announced = track.positionSource === "annoncée" ? "position annoncée" : "";
  const source = [announced, track.mac && track.label ? track.mac : "", shortMotion(track)].filter(Boolean).join("  ");
  setChildText(element, ".menace-etiquette b", title);
  setChildText(element, ".menace-etiquette span", detail);
  setChildText(element, ".menace-etiquette small", source);
  element.setAttribute("aria-label", `Drone ${title}, ${detail}`);
}

function setChildText(root: HTMLElement, selector: string, text: string): void {
  const target = root.querySelector<HTMLElement>(selector);
  if (target && target.textContent !== text) target.textContent = text;
}

function createTruthElement(emitter: SimEmitterState): HTMLElement {
  const element = document.createElement("div");
  element.className = "verite";
  element.append(emitterSymbol(emitter.kind));
  element.insertAdjacentHTML("beforeend", '<span class="verite-etiquette"></span>');
  return element;
}

function updateTruthElement(element: HTMLElement, data: TruthData): void {
  const label = element.querySelector<HTMLElement>(".verite-etiquette");
  const text = `${data.emitter.name}${data.errorM !== null ? `  erreur ${formatDistance(data.errorM)}` : ""}`;
  if (label && label.textContent !== text) label.textContent = text;
  element.classList.toggle("inactif", !data.emitter.isActive);
}
