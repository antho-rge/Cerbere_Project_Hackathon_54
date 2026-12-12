import type { AnnouncedDrone } from "../../shared/protocol.ts";
import { mapFocus, type AppState, type AppStore } from "../state/appState.ts";
import { LABEL_CLASS } from "./labelDeclutter.ts";
import { announcedDroneSymbol, announcedPilotSymbol } from "../ui/symbols.ts";
import { announcedFeatures, flightText, gapText, isAnnouncedInView, linkAnnounced, midpoint, shortUasId, type AnnouncedLink } from "./announcedModel.ts";
import { collection } from "./geometry.ts";
import type { MapView, Overlay } from "./mapView.ts";
import { MarkerSet } from "./markerSet.ts";
import { paletteFor } from "./palette.ts";

const SOURCE = "annonces-geo";

const announcedOverlay: Overlay = {
  sources: [SOURCE],
  layers: (version) => {
    const palette = paletteFor(version);
    return [
      {
        id: "annonces-traine",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "traine"],
        layout: { "line-cap": "round" },
        paint: { "line-color": palette.threat, "line-width": 1, "line-opacity": 0.45, "line-dasharray": [0.5, 2.5] },
      },
      {
        id: "annonces-pilote",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "pilote"],
        paint: { "line-color": palette.inkSoft, "line-width": 1, "line-dasharray": [1, 3], "line-opacity": 0.9 },
      },
      {
        id: "annonces-ecart",
        type: "line",
        source: SOURCE,
        filter: ["all", ["==", ["get", "role"], "ecart"], ["!", ["get", "isSuspect"]]],
        paint: { "line-color": palette.ink, "line-width": 1, "line-dasharray": [4, 3], "line-opacity": 0.8 },
      },
      {
        id: "annonces-ecart-suspect",
        type: "line",
        source: SOURCE,
        filter: ["all", ["==", ["get", "role"], "ecart"], ["get", "isSuspect"]],
        paint: { "line-color": palette.threat, "line-width": 2 },
      },
    ];
  },
};

type DroneData = { drone: AnnouncedDrone; isStale: boolean; isInView: boolean };
type PilotData = { drone: AnnouncedDrone };

const STALE_MS = 10_000;
const GAP_LABEL_MIN_M = 150;

function hasGapLabel(link: AnnouncedLink): boolean {
  return link.drone.isSuspect || (link.drone.gapM ?? 0) >= GAP_LABEL_MIN_M;
}

export class AnnouncedLayer {
  private readonly drones: MarkerSet<DroneData>;
  private readonly pilots: MarkerSet<PilotData>;
  private readonly gaps: MarkerSet<AnnouncedLink>;

  constructor(private readonly view: MapView, store: AppStore, onSelect: (drone: AnnouncedDrone) => void = () => undefined) {
    view.addOverlay(announcedOverlay);
    this.drones = new MarkerSet<DroneData>(view.map, {
      create: createDroneElement,
      update: updateDroneElement,
      position: ({ drone }) => (drone.drone ? [drone.drone.lon, drone.drone.lat] : null),
      onClick: ({ drone }) => onSelect(drone),
    });
    this.pilots = new MarkerSet<PilotData>(view.map, {
      create: createPilotElement,
      update: () => undefined,
      position: ({ drone }) => (drone.pilot ? [drone.pilot.lon, drone.pilot.lat] : null),
    });
    this.gaps = new MarkerSet<AnnouncedLink>(view.map, {
      create: () => {
        const element = document.createElement("div");
        element.className = "ecart-etiquette";
        return element;
      },
      update: updateGapElement,
      position: ({ drone, measured }) => (drone.drone && measured ? midpoint(drone.drone, measured) : null),
    });
    store.subscribe((state, previous) => {
      if (state.server !== previous.server || state.selectedDroneId !== previous.selectedDroneId || state.selectedTrackId !== previous.selectedTrackId) this.render(state);
    });
    view.onStyleReady(() => this.render(store.get()));
  }

  private render(state: AppState): void {
    const announced = state.server?.announced ?? [];
    const links = linkAnnounced(announced, state.server?.tracks ?? []);
    const focusUasId = mapFocus(state).uasId;
    const inView = (drone: AnnouncedDrone) => isAnnouncedInView(drone, focusUasId);
    this.view.setData(SOURCE, collection(announcedFeatures(links, focusUasId)));
    this.drones.sync(announced.map((drone) => ({ id: drone.uasId, data: { drone, isStale: drone.lastSeenMs > STALE_MS, isInView: inView(drone) } })));
    this.pilots.sync(announced.filter(inView).map((drone) => ({ id: drone.uasId, data: { drone } })));
    this.gaps.sync(links.filter((link) => hasGapLabel(link) && inView(link.drone)).map((link) => ({ id: link.drone.uasId, data: link })));
  }
}

function createDroneElement(): HTMLElement {
  const element = document.createElement("div");
  element.className = "annonce";
  element.append(announcedDroneSymbol());
  element.insertAdjacentHTML(
    "beforeend",
    `<div class="annonce-etiquette ${LABEL_CLASS}"><span class="annonce-type">annoncé</span><b class="annonce-id"></b><span class="annonce-vol"></span><span class="annonce-ecart"></span><strong class="annonce-suspect">Suspect</strong></div>`,
  );
  return element;
}

function updateDroneElement(element: HTMLElement, data: DroneData): void {
  const { drone } = data;
  element.classList.toggle("suspect", drone.isSuspect);
  element.classList.toggle("ancien", data.isStale);
  element.classList.toggle("en-vue", data.isInView);
  setChild(element, ".annonce-id", shortUasId(drone.uasId));
  setChild(element, ".annonce-vol", flightText(drone));
  setChild(element, ".annonce-ecart", gapText(drone));
  element.title = drone.uasId;
  element.setAttribute("aria-label", `Position annoncée par Remote ID, ${drone.uasId}, ${flightText(drone)}${drone.isSuspect ? ", suspecte" : ""}`);
}

function createPilotElement(): HTMLElement {
  const element = document.createElement("div");
  element.className = "pilote-annonce";
  element.append(announcedPilotSymbol());
  element.insertAdjacentHTML("beforeend", `<span class="pilote-etiquette ${LABEL_CLASS}">pilote annoncé</span>`);
  return element;
}

function updateGapElement(element: HTMLElement, link: AnnouncedLink): void {
  const text = link.drone.isSuspect ? `${gapText(link.drone)}, suspect` : gapText(link.drone);
  if (element.textContent !== text) element.textContent = text;
  element.classList.toggle("suspect", link.drone.isSuspect);
}

function setChild(root: HTMLElement, selector: string, text: string): void {
  const target = root.querySelector<HTMLElement>(selector);
  if (target && target.textContent !== text) target.textContent = text;
}
