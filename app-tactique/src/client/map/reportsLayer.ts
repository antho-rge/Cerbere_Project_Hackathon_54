import type { Feature } from "geojson";
import type { TrackState } from "../../shared/protocol.ts";
import { mapFocus, type AppState, type AppStore } from "../state/appState.ts";
import { collection } from "./geometry.ts";
import type { MapView, Overlay } from "./mapView.ts";
import { MarkerSet } from "./markerSet.ts";
import { paletteFor } from "./palette.ts";
import { labelFor, placeReports, rangeFeatures, type ReportLabel } from "./reportsModel.ts";

const SOURCE = "releves-geo";

export const reportsOverlay: Overlay = {
  sources: [SOURCE],
  layers: (version) => {
    const threat = paletteFor(version).threat;
    const inView = (focused: number, other: number) => ["case", ["get", "isInView"], focused, other] as unknown as number;
    return [
      {
        id: "releves-anneau",
        type: "fill",
        source: SOURCE,
        filter: ["==", ["get", "role"], "anneau"],
        paint: { "fill-color": threat, "fill-opacity": inView(version === "nuit" ? 0.05 : 0.035, 0.015) },
      },
      {
        id: "releves-anneau-bord",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "anneau-bord"],
        paint: { "line-color": threat, "line-width": 0.75, "line-dasharray": [2, 3], "line-opacity": inView(0.45, 0.2) },
      },
      {
        id: "releves-distance",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "distance"],
        paint: { "line-color": threat, "line-width": 1.25, "line-opacity": inView(0.85, 0.4) },
      },
      {
        id: "releves-ecoute",
        type: "circle",
        source: SOURCE,
        filter: ["==", ["get", "role"], "ecoute"],
        paint: {
          "circle-radius": 21,
          "circle-color": threat,
          "circle-opacity": 0.04,
          "circle-stroke-color": threat,
          "circle-stroke-width": 1,
          "circle-stroke-opacity": inView(0.6, 0.3),
        },
      },
    ];
  },
};

export class ReportsLayer {
  private readonly labels: MarkerSet<ReportLabel>;

  constructor(private readonly view: MapView, store: AppStore, onSelectTrack: (trackId: string) => void) {
    view.addOverlay(reportsOverlay);
    this.labels = new MarkerSet<ReportLabel>(view.map, {
      create: () => createLabelElement(),
      update: updateLabelElement,
      position: (label) => [label.lon, label.lat],
      onClick: (label) => onSelectTrack(label.trackId),
    });
    store.subscribe((state, previous) => {
      if (state.server !== previous.server || state.selectedTrackId !== previous.selectedTrackId || state.selectedDroneId !== previous.selectedDroneId) this.render(state);
    });
    view.onStyleReady(() => this.render(store.get()));
  }

  private render(state: AppState): void {
    const everyone = state.server?.nodes ?? [];
    const focusId = mapFocus(state).trackId;
    const active = (state.server?.tracks ?? []).filter((track: TrackState) => track.status !== "lost");
    const features: Feature[] = [];
    const labels: ReportLabel[] = [];
    const slots = new Map<string, number>();
    for (const track of active) {
      const isInView = track.trackId === focusId;
      for (const placement of placeReports(track, everyone)) {
        features.push(...rangeFeatures(placement, { trackId: track.trackId, isInView }));
        const slot = slots.get(placement.report.nodeId) ?? 0;
        slots.set(placement.report.nodeId, slot + 1);
        labels.push(labelFor(placement, track.trackId, slot, isInView));
      }
    }
    this.view.setData(SOURCE, collection(features));
    this.labels.sync(labels.map((label) => ({ id: label.id, data: label })));
  }
}

function createLabelElement(): HTMLElement {
  const element = document.createElement("div");
  element.className = "releve";
  element.setAttribute("role", "button");
  element.insertAdjacentHTML("beforeend", '<span class="releve-etiquette"></span>');
  return element;
}

function updateLabelElement(element: HTMLElement, label: ReportLabel): void {
  const text = element.querySelector<HTMLElement>(".releve-etiquette");
  if (text && text.textContent !== label.text) text.textContent = label.text;
  element.classList.toggle("en-vue", label.isInView);
  element.classList.toggle("sans-distance", !label.hasRange);
  element.setAttribute("aria-label", label.hasRange ? `Piste ${label.text}` : `Piste ${label.trackId} entendue par ce poste, sans distance`);
}
