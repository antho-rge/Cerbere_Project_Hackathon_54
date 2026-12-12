import * as maplibregl from "maplibre-gl";
import type { Marker } from "maplibre-gl";
import type { CameraPost } from "../../shared/protocol.ts";
import type { AppState, AppStore } from "../state/appState.ts";
import type { CameraControl } from "../state/cameraControl.ts";
import { aimFromPoint, cameraStatusText, cameraWatchers, displayedCameras, handlePoint, type CameraWatcher } from "../state/cameras.ts";
import { formatDeg } from "../ui/format.ts";
import { cameraFeatures } from "./camerasModel.ts";
import { collection } from "./geometry.ts";
import { LABEL_CLASS } from "./labelDeclutter.ts";
import type { MapView, Overlay } from "./mapView.ts";
import { MarkerSet } from "./markerSet.ts";
import { paletteFor } from "./palette.ts";

const SOURCE = "cameras-geo";
const LAYER_IDS = ["cameras-champ", "cameras-arc", "cameras-axe", "cameras-bord"] as const;

export const camerasOverlay: Overlay = {
  sources: [SOURCE],
  layers: (version) => {
    const palette = paletteFor(version);
    const tint = ["case", ["get", "isActive"], palette.cameraActive, palette.camera] as unknown as string;
    const night = version === "nuit";
    return [
      {
        id: "cameras-champ",
        type: "fill",
        source: SOURCE,
        filter: ["==", ["get", "role"], "champ"],
        paint: { "fill-color": tint, "fill-opacity": ["case", ["get", "isSelected"], night ? 0.1 : 0.08, ["get", "isActive"], night ? 0.06 : 0.05, night ? 0.04 : 0.03] as unknown as number },
      },
      {
        id: "cameras-arc",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "arc"],
        paint: { "line-color": tint, "line-width": 1, "line-opacity": 0.55, "line-dasharray": [3, 3] },
      },
      {
        id: "cameras-axe",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "axe"],
        paint: { "line-color": tint, "line-width": 0.75, "line-opacity": ["case", ["get", "isSelected"], 0.9, 0.6] as unknown as number },
      },
      {
        id: "cameras-bord",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "bord"],
        paint: {
          "line-color": tint,
          "line-width": ["case", ["get", "isSelected"], 2.25, ["get", "isActive"], 2, 1.5] as unknown as number,
          "line-opacity": 0.95,
        },
      },
    ];
  },
};

type CameraMark = { camera: CameraPost; watchers: CameraWatcher[]; isSelected: boolean };

export class CamerasLayer {
  private readonly markers: MarkerSet<CameraMark>;
  private readonly handle: Marker;
  private readonly handleElement: HTMLElement;
  private handleCameraId: string | null = null;
  private isHandleHeld = false;

  constructor(private readonly view: MapView, private readonly store: AppStore, private readonly control: CameraControl) {
    view.addOverlay(camerasOverlay);
    this.markers = new MarkerSet<CameraMark>(view.map, {
      create: () => createCameraElement(),
      update: updateCameraElement,
      position: ({ camera }) => [camera.lon, camera.lat],
      draggable: ({ isSelected }) => isSelected,
      onDrag: ({ camera }, lngLat) => control.hold(camera.cameraId, { lat: lngLat.lat, lon: lngLat.lng }),
      onDragEnd: ({ camera }, lngLat) => control.commit(camera.cameraId, { lat: lngLat.lat, lon: lngLat.lng }),
      onClick: ({ camera }) => control.select(camera.cameraId),
    });
    this.handleElement = createHandleElement();
    this.handle = new maplibregl.Marker({ element: this.handleElement, draggable: true, anchor: "center" }).setLngLat([0, 0]);
    this.handle.on("dragstart", () => (this.isHandleHeld = true));
    this.handle.on("drag", () => this.aimWithHandle(false));
    this.handle.on("dragend", () => {
      this.isHandleHeld = false;
      this.aimWithHandle(true);
    });
    this.handleElement.addEventListener("click", (event) => event.stopPropagation());
    store.subscribe((state, previous) => {
      if (state.server !== previous.server || state.selectedCameraId !== previous.selectedCameraId || state.cameraPreview !== previous.cameraPreview || state.settings !== previous.settings) this.render(state);
    });
    view.onStyleReady(() => this.render(store.get()));
  }

  private aimWithHandle(isFinal: boolean): void {
    const cameraId = this.handleCameraId;
    const camera = displayedCameras(this.store.get()).find((item) => item.cameraId === cameraId);
    if (!camera || !cameraId) return;
    const point = this.handle.getLngLat();
    const aim = aimFromPoint(camera, point.lat, point.lng);
    if (isFinal) this.control.commit(cameraId, aim);
    else this.control.hold(cameraId, aim);
  }

  private render(state: AppState): void {
    const isVisible = state.settings.showCameras;
    for (const layerId of LAYER_IDS) this.view.setLayerVisible(layerId, isVisible);
    const cameras = isVisible ? displayedCameras(state) : [];
    const watchers = cameraWatchers(state.server?.tracks ?? []);
    const features = cameras.flatMap((camera) =>
      cameraFeatures(camera, { isActive: (watchers.get(camera.cameraId)?.length ?? 0) > 0, isSelected: camera.cameraId === state.selectedCameraId }),
    );
    this.view.setData(SOURCE, collection(features));
    this.markers.sync(
      cameras.map((camera) => ({ id: camera.cameraId, data: { camera, watchers: watchers.get(camera.cameraId) ?? [], isSelected: camera.cameraId === state.selectedCameraId } })),
    );
    this.placeHandle(cameras.find((camera) => camera.cameraId === state.selectedCameraId) ?? null, watchers);
  }

  private placeHandle(camera: CameraPost | null, watchers: Map<string, CameraWatcher[]>): void {
    if (!camera) {
      this.handleCameraId = null;
      this.isHandleHeld = false;
      this.handle.remove();
      return;
    }
    if (this.handleCameraId !== camera.cameraId) {
      this.handleCameraId = camera.cameraId;
      this.handle.addTo(this.view.map);
    }
    this.handleElement.classList.toggle("sans-orientation", camera.headingDeg === null);
    this.handleElement.classList.toggle("actif", (watchers.get(camera.cameraId)?.length ?? 0) > 0);
    const heading = camera.headingDeg === null ? "orientation à régler" : `azimut ${formatDeg(camera.headingDeg, 1)}, portée ${Math.round(camera.rangeM)} m`;
    this.handleElement.setAttribute("aria-label", `Poignée de ${camera.name} : glisser pour tourner et allonger le champ (${heading})`);
    setText(this.handleElement, ".camera-poignee-texte", camera.headingDeg === null ? "glisser pour orienter" : `${formatDeg(camera.headingDeg)} · ${Math.round(camera.rangeM)} m`);
    if (this.isHandleHeld) return;
    const point = handlePoint(camera);
    this.handle.setLngLat([point.lon, point.lat]);
  }
}

function createCameraElement(): HTMLElement {
  const root = document.createElement("div");
  root.className = "camera";
  root.setAttribute("role", "button");
  root.tabIndex = 0;
  root.insertAdjacentHTML(
    "beforeend",
    `<span class="camera-repere" aria-hidden="true"></span><div class="camera-etiquette ${LABEL_CLASS}"><b class="camera-nom"></b><span class="camera-etat"></span></div>`,
  );
  return root;
}

function updateCameraElement(element: HTMLElement, mark: CameraMark): void {
  const { camera, watchers, isSelected } = mark;
  const isActive = watchers.length > 0;
  element.classList.toggle("actif", isActive);
  element.classList.toggle("choisi", isSelected);
  element.classList.toggle("sans-orientation", camera.headingDeg === null);
  const status = cameraStatusText(camera, watchers);
  setText(element, ".camera-nom", camera.name);
  setText(element, ".camera-etat", status);
  const label = `Caméra ${camera.name}${status ? `, ${status}` : ""}${isSelected ? ", choisie : glisser pour déplacer" : ""}`;
  if (element.getAttribute("aria-label") !== label) element.setAttribute("aria-label", label);
}

function createHandleElement(): HTMLElement {
  const root = document.createElement("div");
  root.className = "camera-poignee";
  root.setAttribute("role", "slider");
  root.tabIndex = 0;
  root.insertAdjacentHTML("beforeend", `<span class="camera-poignee-point" aria-hidden="true"></span><span class="camera-poignee-texte" aria-hidden="true"></span>`);
  return root;
}

function setText(root: HTMLElement, selector: string, text: string): void {
  const target = root.querySelector<HTMLElement>(selector);
  if (target && target.textContent !== text) target.textContent = text;
}
