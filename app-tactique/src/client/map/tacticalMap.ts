import type { NodeState, SimEmitterState } from "../../shared/protocol.ts";
import type { Connection } from "../net/connection.ts";
import type { AppStore, Basemap, RenderMode } from "../state/appState.ts";
import type { CameraControl } from "../state/cameraControl.ts";
import { updateSettings } from "../state/appState.ts";
import { h, markSegment, segmented } from "../ui/dom.ts";
import { freshnessOf } from "../ui/format.ts";
import { AgentsLayer } from "./agentsLayer.ts";
import { AnnouncedLayer } from "./announcedLayer.ts";
import { CamerasLayer } from "./camerasLayer.ts";
import { addScale, NorthArrow } from "./chrome.ts";
import { LabelDeclutter } from "./labelDeclutter.ts";
import { MapView } from "./mapView.ts";
import { ReportsLayer } from "./reportsLayer.ts";
import { BASEMAP_LABELS } from "./style.ts";
import { TracksLayer } from "./tracksLayer.ts";
import { UtmGrid } from "./utmGrid.ts";

export const RENDER_LABELS: Record<RenderMode, string> = {
  heatmap: "Chaleur",
  ellipse: "Ellipse",
  point: "Point",
  faisceaux: "Faisceaux",
  combine: "Combiné",
};

export type TacticalMapOptions = {
  isEditable: () => boolean;
  onMapClick?: (lat: number, lon: number) => boolean;
  cameras?: CameraControl;
};

export class TacticalMap {
  readonly element: HTMLElement;
  readonly view: MapView;
  private readonly controls: HTMLElement;
  private hasCentered = false;

  constructor(private readonly store: AppStore, private readonly connection: Connection, options: TacticalMapOptions) {
    const canvasHost = h("div", { class: "carte-canvas" });
    this.controls = h("div", { class: "carte-reglages" });
    this.element = h("div", { class: "carte" }, canvasHost, this.controls);
    const settings = store.get().settings;
    this.view = new MapView(canvasHost, settings.version, settings.basemap);
    (window as unknown as { __carteTactique?: unknown }).__carteTactique = this.view.map;
    new UtmGrid(this.view, this.element);
    const tileNotice = h("p", { class: "carte-avis", role: "status", hidden: true }, "Fond de carte incomplet : réseau lent ou coupé. Les tuiles déjà vues restent en cache.");
    this.element.append(tileNotice);
    let noticeTimer: ReturnType<typeof setTimeout> | null = null;
    this.view.onTileTrouble(() => {
      tileNotice.hidden = false;
      if (noticeTimer) clearTimeout(noticeTimer);
      noticeTimer = setTimeout(() => (tileNotice.hidden = true), 8000);
    });
    const north = new NorthArrow(this.view);
    this.element.append(north.element);
    addScale(this.view);
    if (options.cameras) new CamerasLayer(this.view, store, options.cameras);
    new ReportsLayer(this.view, store, (trackId) => store.set({ selectedTrackId: trackId, selectedDroneId: null }));
    new AgentsLayer(this.view, store, {
      canDrag: (node) => options.isEditable() && (node.isSimulated === true || node.kind === "sim"),
      onDrag: (node, lat, lon) => connection.control({ action: "moveAgent", nodeId: node.nodeId, lat, lon }),
      onSelect: (node: NodeState) => store.set({ selectedNodeId: node.nodeId }),
    });
    new AnnouncedLayer(this.view, store, (announced) => {
      const drone = (store.get().server?.drones ?? []).find((item) => item.announcedId === announced.uasId);
      if (drone) store.set({ selectedDroneId: drone.droneId });
      else if (announced.trackId) store.set({ selectedTrackId: announced.trackId, selectedDroneId: null });
    });
    new TracksLayer(this.view, store, {
      onSelectTrack: (track) => store.set({ selectedTrackId: track.trackId, selectedDroneId: null }),
      canDragEmitter: () => options.isEditable(),
      onDragEmitter: (emitter: SimEmitterState, lat, lon) => connection.control({ action: "moveEmitter", emitterId: emitter.emitterId, lat, lon }),
      onSelectEmitter: (emitter) => store.set({ selectedEmitterId: emitter.emitterId }),
    });
    this.view.map.on("click", (event) => {
      if (options.onMapClick?.(event.lngLat.lat, event.lngLat.lng)) return;
      store.set({ selectedNodeId: null, selectedEmitterId: null });
    });
    this.view.map.on("dragstart", () => {
      if (store.get().settings.isFollowingMe) updateSettings(store, { isFollowingMe: false });
    });
    store.select(
      (state) => state.settings,
      (current) => this.view.setLook(current.version, current.basemap),
    );
    const declutter = new LabelDeclutter(this.view.map);
    store.subscribe((state, previous) => {
      if (state.server !== previous.server || state.selectedDroneId !== previous.selectedDroneId || state.selectedTrackId !== previous.selectedTrackId) declutter.schedule();
      if (state.server !== previous.server && !this.hasCentered) this.centerOnScene();
      if (state.pose !== previous.pose && state.settings.isFollowingMe && state.settings.view === "operateur" && state.pose) {
        this.view.map.easeTo({ center: [state.pose.lon, state.pose.lat], duration: 600 });
        this.hasCentered = true;
      }
    });
  }

  buildControls(parts: { basemap?: boolean; render?: boolean }): void {
    this.controls.replaceChildren();
    const settings = this.store.get().settings;
    if (parts.render) {
      const render = segmented<RenderMode>(
        "Rendu des pistes",
        (Object.keys(RENDER_LABELS) as RenderMode[]).map((value) => ({ value, text: RENDER_LABELS[value] })),
        settings.render,
        (value) => updateSettings(this.store, { render: value }),
      );
      this.store.select((state) => state.settings.render, (value) => markSegment(render, value));
      this.controls.append(render);
    }
    if (parts.basemap) {
      const basemap = segmented<Basemap>(
        "Fond de carte",
        (Object.keys(BASEMAP_LABELS) as Basemap[]).map((value) => ({ value, text: BASEMAP_LABELS[value] })),
        settings.basemap,
        (value) => updateSettings(this.store, { basemap: value }),
      );
      basemap.classList.add("fonds");
      this.store.select((state) => state.settings.basemap, (value) => markSegment(basemap, value));
      this.controls.append(basemap);
    }
  }

  centerOnScene(): void {
    const state = this.store.get();
    const points = (state.server?.nodes ?? [])
      .filter((node) => node.lat !== null && node.lon !== null && freshnessOf(node) !== "perdu")
      .map((node) => [node.lon!, node.lat!] as [number, number]);
    for (const track of state.server?.tracks ?? []) if (track.estimate && track.estimate.cep90M < 500) points.push([track.estimate.lon, track.estimate.lat]);
    for (const drone of state.server?.announced ?? []) if (drone.drone) points.push([drone.drone.lon, drone.drone.lat]);
    if (state.pose) points.push([state.pose.lon, state.pose.lat]);
    if (points.length === 0) {
      const sim = state.server?.sim;
      if (sim) this.view.map.jumpTo({ center: [sim.centerLon, sim.centerLat], zoom: 15 });
      return;
    }
    this.hasCentered = true;
    const lons = points.map((point) => point[0]);
    const lats = points.map((point) => point[1]);
    const padding = Math.min(80, this.view.map.getCanvas().clientWidth / 8);
    this.view.map.fitBounds(
      [
        [Math.min(...lons), Math.min(...lats)],
        [Math.max(...lons), Math.max(...lats)],
      ],
      { padding, maxZoom: 16, duration: 0 },
    );
  }

  resize(): void {
    this.view.map.resize();
  }
}
