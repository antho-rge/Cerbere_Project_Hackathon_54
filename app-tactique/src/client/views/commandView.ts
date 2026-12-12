import type { DroneRecord, NodeState, TrackState } from "../../shared/protocol.ts";
import { reportsBounds } from "../map/reportsModel.ts";
import type { Connection } from "../net/connection.ts";
import { SimPathsLayer } from "../map/simPathsLayer.ts";
import { TacticalMap } from "../map/tacticalMap.ts";
import type { AppStore } from "../state/appState.ts";
import { MAP_PANELS, SHEETS, navigationUrl, type MapPanelId, type Navigation, type SheetId } from "../state/navigation.ts";
import type { Registration } from "../state/registration.ts";
import { withAntenna } from "../state/capturePoint.ts";
import { cameraControl } from "../state/cameraControl.ts";
import { serverCameras } from "../state/cameras.ts";
import { cameraPlacementNotice } from "../ui/cameraPlacement.ts";
import { cameraSection } from "../ui/cameraSection.ts";
import { cameraSheet } from "../ui/cameraSheet.ts";
import { capableAgents, knownOrders, suggestedOrder, suggestedParams, isOrderOpen } from "../state/orderModel.ts";
import { agentButton } from "../ui/agentButton.ts";
import { agentRoster } from "../ui/agentRoster.ts";
import { announcedList } from "../ui/announcedList.ts";
import { authBanner } from "../ui/authBanner.ts";
import { h } from "../ui/dom.ts";
import { droneRegister } from "../ui/droneRegister.ts";
import { droneSheet } from "../ui/droneSheet.ts";
import { eventLog } from "../ui/eventLog.ts";
import { connectionBadge, versionSwitch, viewSwitch } from "../ui/header.ts";
import { legend } from "../ui/legend.ts";
import { listeningSheet } from "../ui/listeningSheet.ts";
import { orderContext, orderForm } from "../ui/orderForm.ts";
import { orderList } from "../ui/orderList.ts";
import { qrButton } from "../ui/qr.ts";
import { SimEditor } from "../ui/simEditor.ts";
import { simPanel } from "../ui/simPanel.ts";
import { spectrumLive } from "../ui/spectrumLive.ts";
import { journalView } from "../ui/journalView.ts";
import { overviewStrip } from "../ui/overview.ts";
import { loadDroneManifest } from "../state/droneImages.ts";
import type { JournalTarget } from "../state/journal.ts";
import type { TacticalAlert } from "../state/overview.ts";
import { asTabPanel, tabBar } from "../ui/tabs.ts";
import { threatReadout } from "../ui/threatReadout.ts";
import { trackList } from "../ui/trackList.ts";

export function mountCommandView(root: HTMLElement, store: AppStore, connection: Connection, registration: Registration): void {
  void loadDroneManifest();
  const editor = new SimEditor(store, connection);
  const cameras = cameraControl(store, connection);
  const tactical = new TacticalMap(store, connection, {
    isEditable: () => true,
    cameras,
    onMapClick: (lat, lon) => {
      const placement = store.get().cameraPlacement;
      if (!placement) return editor.handleMapClick(lat, lon);
      store.set({ cameraPlacement: null });
      cameras.create({ name: placement.name, lat, lon, heightM: placement.heightM, hfovDeg: placement.hfovDeg });
      return true;
    },
  });
  editor.attachPaths(new SimPathsLayer(tactical.view, store));
  tactical.buildControls({ render: true, basemap: true });

  const navigate = (patch: Partial<Navigation>) => {
    const navigation = { ...store.get().navigation, ...patch };
    store.set({ navigation });
    try {
      history.replaceState(history.state, "", navigationUrl(location.href, navigation));
    } catch {
      return;
    }
  };
  const focusOn = (lat: number | null | undefined, lon: number | null | undefined) => {
    if (lat === null || lat === undefined || lon === null || lon === undefined) return;
    if (store.get().navigation.sheet !== "carte") {
      navigate({ sheet: "carte" });
      requestAnimationFrame(() => {
        tactical.resize();
        tactical.view.map.jumpTo({ center: [lon, lat], zoom: Math.max(tactical.view.map.getZoom(), 15) });
      });
      return;
    }
    tactical.view.map.easeTo({ center: [lon, lat], duration: 500 });
  };
  const focusTrack = (track: TrackState) => {
    if (track.estimate) return focusOn(track.estimate.lat, track.estimate.lon);
    const bounds = reportsBounds(track, store.get().server?.nodes ?? []);
    if (!bounds) return;
    const frame = () => {
      const padding = Math.min(80, tactical.view.map.getCanvas().clientWidth / 8);
      tactical.view.map.fitBounds(bounds, { padding, maxZoom: 17, duration: 500 });
    };
    if (store.get().navigation.sheet === "carte") return frame();
    navigate({ sheet: "carte" });
    requestAnimationFrame(() => {
      tactical.resize();
      frame();
    });
  };
  const mapCenter = () => {
    const center = tactical.view.map.getCenter();
    return { lat: center.lat, lon: center.lng };
  };

  const launchOnDrone = (drone: DroneRecord | null) => {
    const state = store.get();
    if (drone) store.set({ selectedDroneId: drone.droneId });
    const context = orderContext(store.get());
    const order = suggestedOrder(context);
    const capable = capableAgents(state.server?.nodes ?? [], order).map((node) => node.nodeId);
    const witnesses = drone ? capable.filter((nodeId) => drone.seenBy.includes(nodeId)) : [];
    store.set({ orderDraft: { order, params: suggestedParams(order, context), nodeIds: witnesses.length > 0 ? witnesses : capable.slice(0, 1), t: Date.now() } });
    navigate({ sheet: "taches" });
  };
  const launchOnNode = (node: NodeState) => {
    const context = orderContext(store.get());
    const known = knownOrders(node);
    const preferred = suggestedOrder(context);
    const order = known.includes(preferred) ? preferred : known[0] ?? preferred;
    store.set({ orderDraft: { order, params: suggestedParams(order, context), nodeIds: [node.nodeId], t: Date.now() } });
    navigate({ sheet: "taches" });
  };

  const launchOnTrack = (track: TrackState) => {
    const drone = (store.get().server?.drones ?? []).find((item) => item.trackIds.includes(track.trackId)) ?? null;
    store.set({ selectedTrackId: track.trackId });
    launchOnDrone(drone);
  };
  const openDrone = (drone: DroneRecord) => {
    store.set({ selectedDroneId: drone.droneId });
    navigate({ sheet: "drones" });
  };
  const openTrackById = (trackId: string) => {
    const track = (store.get().server?.tracks ?? []).find((item) => item.trackId === trackId);
    store.set({ selectedTrackId: trackId, selectedDroneId: null });
    navigate({ sheet: "carte", panel: "pistes" });
    if (track) requestAnimationFrame(() => focusTrack(track));
  };
  const openCamera = (cameraId: string) => {
    const camera = serverCameras(store.get()).find((item) => item.cameraId === cameraId);
    cameras.select(cameraId);
    navigate({ sheet: "carte" });
    if (camera) focusOn(camera.lat, camera.lon);
  };
  const openJournalTarget = (target: JournalTarget) => {
    if (target.kind === "piste") return openTrackById(target.id);
    if (target.kind === "drone") {
      store.set({ selectedDroneId: target.id });
      return navigate({ sheet: "drones" });
    }
    const node = (store.get().server?.nodes ?? []).find((item) => item.nodeId === target.id);
    store.set({ selectedNodeId: target.id });
    if (node && node.lat !== null) focusOn(node.lat, node.lon);
    else navigate({ sheet: "agents" });
  };
  const openAlert = (alert: TacticalAlert) => {
    if (alert.trackId && (store.get().server?.tracks ?? []).some((track) => track.trackId === alert.trackId)) return openTrackById(alert.trackId);
    if (alert.droneId) {
      store.set({ selectedDroneId: alert.droneId });
      navigate({ sheet: "drones" });
    }
  };
  const spectrum = spectrumLive(store, connection);
  const journal = journalView(store, openJournalTarget);
  const overview = overviewStrip(store, openAlert);
  const mapPanels: Record<MapPanelId, HTMLElement> = {
    pistes: trackList(store, { focus: focusTrack, launchTask: launchOnTrack, openDrone, openCamera }),
    annonces: announcedList(store, (drone) => focusOn(drone.drone?.lat, drone.drone?.lon)),
    spectre: spectrum.element,
    journal: eventLog(store, { openAll: () => navigate({ sheet: "journal" }) }),
    simulation: simPanel(store, connection, editor, mapCenter),
  };
  const panelTabs = tabBar(
    "Panneaux de la carte",
    "panneau",
    MAP_PANELS,
    (panel) => {
      cameras.select(null);
      navigate({ panel });
    },
    "onglets",
  );
  const panelHost = h("div", { class: "panneaux" });
  for (const panel of MAP_PANELS) panelHost.append(asTabPanel(mapPanels[panel.id], "panneau", panel.id));
  const cameraFiche = cameraSheet(store, cameras, {
    back: () => cameras.select(null),
    focus: (camera) => focusOn(camera.lat, camera.lon),
    openTrack: openTrackById,
  });
  panelHost.append(cameraFiche);

  const sheetTabs = tabBar("Feuillets", "feuillet", SHEETS, (sheet) => navigate({ sheet }), "feuillets");
  const readout = threatReadout(store, () => {
    const state = store.get();
    const drone = state.server?.drones?.find((item) => item.droneId === state.selectedDroneId) ?? null;
    launchOnDrone(drone);
  });
  const header = h(
    "header",
    { class: "cartouche" },
    h("div", { class: "titre" }, h("h1", {}, "Repérage drone"), h("p", { class: "sous-titre" }, "Feuille de situation")),
    connectionBadge(store),
    h("div", { class: "commandes-entete" }, agentButton(store, registration), viewSwitch(store), versionSwitch(store), qrButton(store)),
    sheetTabs.element,
    authBanner(store),
  );
  const side = h("aside", { class: "marge" }, overview.element, readout, panelTabs.element, panelHost);
  const mapFrame = asTabPanel(h("main", { class: "cadre-carte" }, tactical.element, cameraPlacementNotice(store), legend(store), overview.toast), "feuillet", "carte");
  const dronesSheet = asTabPanel(
    h(
      "section",
      { class: "feuille feuille-drones" },
      droneRegister(store, connection, (drone) => {
        store.set({ selectedDroneId: drone.droneId });
        if (window.matchMedia("(max-width: 900px)").matches) dronesSheet.querySelector(".feuille-marge")?.scrollIntoView({ block: "start" });
      }),
      h("div", { class: "feuille-marge" }, droneSheet(store, connection, { showOnMap: (drone) => showDrone(drone), launchTask: launchOnDrone })),
    ),
    "feuillet",
    "drones",
  );
  const agentsSheet = asTabPanel(
    h(
      "section",
      { class: "feuille feuille-agents" },
      agentRoster(store, {
        focus: (node) => {
          store.set({ selectedNodeId: node.nodeId });
          focusOn(node.lat, node.lon);
        },
        launchTask: launchOnNode,
        changeAntenna: (point, preset) => {
          connection.control({ action: "setCapturePoint", point: withAntenna(point, preset) });
        },
        clearCapturePoint: (node) => {
          connection.control({ action: "clearCapturePoint", targetNodeId: node.nodeId });
        },
      }),
      cameraSection(store, cameras, {
        open: (camera) => openCamera(camera.cameraId),
        placeOnMap: () => navigate({ sheet: "carte" }),
      }),
    ),
    "feuillet",
    "agents",
  );
  const tasksSheet = asTabPanel(h("section", { class: "feuille feuille-taches" }, orderForm(store, connection), orderList(store, connection)), "feuillet", "taches");
  const listenSheet = asTabPanel(
    h("section", { class: "feuille feuille-ecoute" }, listeningSheet(store, { showOnMap: (lat, lon) => focusOn(lat, lon) })),
    "feuillet",
    "ecoute",
  );
  const journalSheet = asTabPanel(h("section", { class: "feuille feuille-journal" }, journal.element), "feuillet", "journal");
  const sheets: Record<SheetId, HTMLElement[]> = { carte: [mapFrame, side], drones: [dronesSheet], agents: [agentsSheet], taches: [tasksSheet], ecoute: [listenSheet], journal: [journalSheet] };
  const layout = h("div", { class: "commandement" }, header, mapFrame, side, dronesSheet, agentsSheet, tasksSheet, listenSheet, journalSheet);
  root.append(layout);

  const showDrone = (drone: DroneRecord) => {
    store.set({ selectedDroneId: drone.droneId, selectedTrackId: drone.trackIds[0] ?? store.get().selectedTrackId });
    focusOn(drone.position?.lat, drone.position?.lon);
  };

  function showPanels(selectedCameraId: string | null, panel: MapPanelId): void {
    for (const item of MAP_PANELS) mapPanels[item.id].hidden = selectedCameraId !== null || item.id !== panel;
    cameraFiche.hidden = selectedCameraId === null;
  }

  store.select(
    (state) => state.navigation,
    (navigation) => {
      layout.dataset.onglet = navigation.sheet;
      for (const [sheet, elements] of Object.entries(sheets)) for (const element of elements) element.hidden = sheet !== navigation.sheet;
      sheetTabs.mark(navigation.sheet);
      panelTabs.mark(navigation.panel);
      showPanels(store.get().selectedCameraId, navigation.panel);
      if (navigation.sheet === "carte") requestAnimationFrame(() => tactical.resize());
      spectrum.setActive(navigation.sheet === "carte" && navigation.panel === "spectre");
      journal.setActive(navigation.sheet === "journal");
    },
  );
  store.subscribe((state, previous) => {
    if (state.selectedTrackId && state.selectedTrackId !== previous.selectedTrackId && state.navigation.sheet === "carte" && state.navigation.panel !== "pistes") navigate({ panel: "pistes" });
    if (state.selectedTrackId && state.selectedTrackId !== previous.selectedTrackId && state.selectedCameraId) cameras.select(null);
    if (state.selectedCameraId !== previous.selectedCameraId) showPanels(state.selectedCameraId, state.navigation.panel);
  });
  store.subscribe((state, previous) => {
    if (state.server === previous.server) return;
    const actives = (state.server?.drones ?? []).filter((drone) => drone.status === "actif").length;
    const openOrders = (state.server?.orders ?? []).filter(isOrderOpen).length;
    const field = (state.server?.nodes ?? []).filter((node) => node.kind !== "ui" && node.online !== false).length;
    sheetTabs.counter("drones").textContent = actives > 0 ? String(actives) : "";
    sheetTabs.counter("agents").textContent = field > 0 ? String(field) : "";
    sheetTabs.counter("taches").textContent = openOrders > 0 ? String(openOrders) : "";
    const heard = state.server?.heard;
    sheetTabs.counter("ecoute").textContent = heard && heard.wifi + heard.ble > 0 ? String(heard.wifi + heard.ble) : "";
  });
  new ResizeObserver(() => tactical.resize()).observe(mapFrame);
}
