import type { Feature, Position } from "geojson";
import type { AppStore } from "../state/appState.ts";
import { collection, feature } from "./geometry.ts";
import type { MapView, Overlay } from "./mapView.ts";
import { paletteFor } from "./palette.ts";

const SOURCE = "sim-chemins";

const simPathsOverlay: Overlay = {
  sources: [SOURCE],
  layers: (version) => {
    const palette = paletteFor(version);
    return [
      {
        id: "sim-chemins-ligne",
        type: "line",
        source: SOURCE,
        paint: {
          "line-color": ["match", ["get", "role"], "drone", palette.threat, "brouillon", palette.hydro, palette.inkSoft],
          "line-width": ["match", ["get", "role"], "brouillon", 2.5, 1.5],
          "line-dasharray": [3, 2],
          "line-opacity": 0.8,
        },
      },
      {
        id: "sim-chemins-points",
        type: "circle",
        source: SOURCE,
        filter: ["==", ["geometry-type"], "Point"],
        paint: { "circle-radius": 4, "circle-color": palette.paper, "circle-stroke-color": palette.hydro, "circle-stroke-width": 2 },
      },
    ];
  },
};

export class SimPathsLayer {
  private draft: Position[] = [];

  constructor(private readonly view: MapView, private readonly store: AppStore) {
    view.addOverlay(simPathsOverlay);
    store.subscribe((state, previous) => {
      if (state.server?.sim !== previous.server?.sim) this.render();
    });
  }

  setDraft(points: Position[]): void {
    this.draft = points;
    this.render();
  }

  private render(): void {
    const sim = this.store.get().server?.sim;
    const features: Feature[] = [];
    const isShown = this.store.get().settings.view === "commandement";
    if (sim && isShown) {
      for (const path of Object.values(sim.agentPaths ?? {})) if (path.length > 1) features.push(feature({ type: "LineString", coordinates: path }, { role: "agent" }));
      for (const path of Object.values(sim.emitterPaths ?? {})) if (path.length > 1) features.push(feature({ type: "LineString", coordinates: path }, { role: "drone" }));
    }
    if (this.draft.length > 1) features.push(feature({ type: "LineString", coordinates: this.draft }, { role: "brouillon" }));
    for (const point of this.draft) features.push(feature({ type: "Point", coordinates: point }, { role: "brouillon" }));
    this.view.setData(SOURCE, collection(features));
  }
}
