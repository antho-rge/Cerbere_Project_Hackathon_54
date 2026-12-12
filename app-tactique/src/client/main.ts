import type { HelloMessage } from "../shared/protocol.ts";
import { Connection } from "./net/connection.ts";
import { applyServerMessage } from "./net/router.ts";
import { demoFilter } from "./demo/demoFilter.ts";
import { installHeadLinks, registerServiceWorker } from "./pwa.ts";
import { GpsWatcher } from "./sensors/gps.ts";
import { OrientationTracker } from "./sensors/orientationSource.ts";
import { PoseSender } from "./sensors/poseSender.ts";
import { startSimulatedSensors } from "./sensors/simulatedSensors.ts";
import { ScreenWakeLock } from "./sensors/wakeLock.ts";
import { createAppStore, type View } from "./state/appState.ts";
import { defaultView, loadNodeId, loadSettings, rememberNodeId, saveSettings } from "./state/preferences.ts";
import { choiceFromParam, helloClassFor, loadRegistration, saveRegistration, viewFor, type Registration } from "./state/registration.ts";
import { navigationFrom } from "./state/navigation.ts";
import { loadToken } from "./state/token.ts";
import { mountCommandView } from "./views/commandView.ts";
import { mountOperatorView } from "./views/operatorView.ts";
import { registrationSheet } from "./views/registrationView.ts";

const THEME_COLORS = { jour: "#f2f3f3", nuit: "#0d0f11" } as const;
const VIEWS: readonly View[] = ["operateur", "commandement"];

function isPhoneScreen(): boolean {
  return defaultView() === "operateur";
}

function forcedView(params: URLSearchParams): View | null {
  const value = params.get("vue") ?? params.get("view");
  return VIEWS.find((view) => view === value) ?? null;
}

function registrationFromParams(params: URLSearchParams): Registration | null {
  const choice = choiceFromParam(params.get("agent"));
  if (!choice) return null;
  const phoneNodeId = params.get("noeud");
  if (choice === "pose" && phoneNodeId) {
    rememberNodeId("operateur", phoneNodeId);
    const registration = { choice, pcNodeId: null, phoneNodeId };
    saveRegistration(registration);
    return registration;
  }
  return { choice, pcNodeId: null, phoneNodeId: null };
}

function start(params: URLSearchParams, registration: Registration): void {
  const view = forcedView(params) ?? viewFor(registration.choice, isPhoneScreen());
  const settings = { ...loadSettings(params), view };
  const store = createAppStore(settings, loadNodeId(params, view), navigationFrom(params));
  const accessToken = loadToken(params);
  const html = document.documentElement;
  html.dataset.version = settings.version;
  html.dataset.vue = view;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", THEME_COLORS[settings.version]);
  document.title = view === "operateur" ? "Terrain, repérage drone" : "Commandement, repérage drone";
  store.subscribe((state, previous) => {
    if (state.settings !== previous.settings) saveSettings(state.settings);
  });

  const isOperator = view === "operateur";
  const agentClass = helloClassFor(registration.choice, view);
  const makeHello = (): HelloMessage => {
    const state = store.get();
    return {
      type: "hello",
      nodeId: state.selfNodeId,
      name: isOperator ? state.settings.name : "Écran commandement",
      kind: isOperator ? "phone" : "ui",
      ...(agentClass ? { agentClass } : {}),
      ...(accessToken ? { token: accessToken } : {}),
    };
  };
  const connection = new Connection(store, makeHello);
  const stateFilter = demoFilter(params.get("demo"));
  connection.onMessage((message) => applyServerMessage(store, message, stateFilter));

  const app = document.getElementById("app");
  if (!app) return;
  app.replaceChildren();
  if (isOperator) {
    const orientation = new OrientationTracker(store);
    const gps = new GpsWatcher(store);
    const wakeLock = new ScreenWakeLock(store);
    new PoseSender(store, connection);
    mountOperatorView(app, store, connection, { gps, orientation, wakeLock }, registration);
    if (params.get("capteurs") === "simules") startSimulatedSensors(store, orientation);
    else void gps.watchPermission();
  } else {
    mountCommandView(app, store, connection, registration);
  }
  connection.start();
  (window as unknown as { __appTactique?: unknown }).__appTactique = { store, connection };
}

function boot(): void {
  const params = new URLSearchParams(location.search);
  installHeadLinks();
  registerServiceWorker();
  const registration = registrationFromParams(params) ?? loadRegistration();
  if (registration) {
    start(params, registration);
    return;
  }
  const app = document.getElementById("app");
  if (!app) return;
  const phone = isPhoneScreen();
  const settings = loadSettings(params);
  saveSettings(settings);
  document.documentElement.dataset.version = settings.version;
  document.documentElement.dataset.vue = "inscription";
  document.title = "Enregistrer cet appareil, repérage drone";
  app.append(
    registrationSheet(
      { selfNodeId: loadNodeId(params, phone ? "operateur" : "commandement"), isPhoneScreen: phone, name: settings.name, publicUrl: null, current: null },
      (chosen) => start(params, chosen),
    ),
  );
}

boot();
