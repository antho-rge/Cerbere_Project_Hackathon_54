import type { Connection } from "../net/connection.ts";
import { TacticalMap } from "../map/tacticalMap.ts";
import type { GpsWatcher } from "../sensors/gps.ts";
import type { OrientationTracker } from "../sensors/orientationSource.ts";
import type { ScreenWakeLock } from "../sensors/wakeLock.ts";
import type { AppState, AppStore, PermissionLevel } from "../state/appState.ts";
import { updateSettings } from "../state/appState.ts";
import { Alerter } from "../ui/alert.ts";
import { CompassDial, HeadingTape } from "../ui/dial.ts";
import { h, setText } from "../ui/dom.ts";
import { formatAzimuth, formatDeg, formatDistance, MODE_LABELS } from "../ui/format.ts";
import { connectionBadge } from "../ui/header.ts";
import { bearingDialog } from "./bearingSweep.ts";
import { calibrationDialog } from "./calibration.ts";
import { computeGuidance, readSignal } from "./guidance.ts";
import { settingsDialog } from "./settingsDialog.ts";
import type { Registration } from "../state/registration.ts";
import { authBanner } from "../ui/authBanner.ts";

export type OperatorSensors = { gps: GpsWatcher; orientation: OrientationTracker; wakeLock: ScreenWakeLock };

const PERMISSION_TEXT: Record<PermissionLevel, string> = {
  inconnu: "à activer",
  demande: "en attente",
  accorde: "actif",
  refuse: "refusé",
  indisponible: "absent",
};

const VIRTUAL_SDR_KEY = "app-tactique.sdr-virtuel";
const SEGMENTS = 24;

export function mountOperatorView(root: HTMLElement, store: AppStore, connection: Connection, sensors: OperatorSensors, registration: Registration): void {
  const isDialOnly = store.get().settings.isDialOnly;
  const tactical = new TacticalMap(store, connection, { isEditable: () => false });
  const banner = h("div", { class: "alerte", role: "alert", hidden: true });
  const alerter = new Alerter(store, (text) => {
    banner.textContent = text;
    banner.hidden = false;
    setTimeout(() => (banner.hidden = true), 6000);
  });
  alerter.startSignalTicks(() => readSignal(store.get()).level);

  const calibration = calibrationDialog(store);
  const sweep = bearingDialog(store, connection);
  const settings = settingsDialog(store, connection, registration);

  const gpsChip = h("button", { type: "button", class: "puce", "data-capteur": "gps" });
  const compassChip = h("button", { type: "button", class: "puce", "data-capteur": "boussole" });
  const header = h(
    "header",
    { class: "bandeau" },
    connectionBadge(store),
    gpsChip,
    compassChip,
    h("button", { type: "button", class: "bouton-reglages", "aria-label": "Réglages", onclick: () => settings.open() }, h("span", { "aria-hidden": "true" }, "≡"), h("span", { class: "visuel-cache" }, "Réglages")),
  );

  const dial = new CompassDial();
  const tape = new HeadingTape();
  const signalValue = h("output", { class: "signal-valeur" });
  const signalUnit = h("span", { class: "signal-unite" });
  const signalMode = h("span", { class: "signal-mode" });
  const meter = h("div", { class: "s-metre", "aria-hidden": "true" }, ...Array.from({ length: SEGMENTS }, () => h("i")));
  const instruction = h("p", { class: "consigne", "aria-live": "polite" });
  const detail = h("p", { class: "consigne-detail" });
  const elevation = h("p", { class: "elevation mono" });
  const center = h("div", { class: "cadran-centre" }, signalValue, signalUnit, signalMode);
  const dialBox = h("div", { class: "gonio-cadran" }, dial.element, center);
  const gonio = h(
    "section",
    { class: "gonio", "aria-label": "Goniomètre" },
    isDialOnly ? tape.element : null,
    dialBox,
    h("div", { class: "gonio-texte" }, instruction, detail, meter, elevation),
  );

  const sdrButton = h("button", { type: "button", class: "action" });
  const startButton = h("button", { type: "button", class: "action principal" }, "Activer les capteurs");
  const mapToggle = h("button", { type: "button", class: "action carte-bascule" }, "Carte");
  const actions = h(
    "nav",
    { class: "actions", "aria-label": "Actions" },
    startButton,
    h("button", { type: "button", class: "action", onclick: () => sweep.open() }, "Relèvement"),
    h("button", { type: "button", class: "action", onclick: () => calibration.open() }, "Calibrer"),
    sdrButton,
    isDialOnly ? mapToggle : null,
  );
  const followButton = h("button", { type: "button", class: "suivre", "aria-pressed": "true" }, "Me suivre");
  const mapZone = h("section", { class: "zone-carte", "aria-label": "Carte" }, tactical.element, followButton);
  const layout = h("div", { class: isDialOnly ? "operateur cadran-seul" : "operateur" }, header, banner, mapZone, gonio, actions);
  const access = authBanner(store);
  access.classList.add("flottant");
  root.append(layout, access);
  new ResizeObserver(() => tactical.resize()).observe(mapZone);

  mapToggle.addEventListener("click", () => {
    layout.classList.toggle("carte-ouverte");
    tactical.resize();
  });
  followButton.addEventListener("click", () => updateSettings(store, { isFollowingMe: !store.get().settings.isFollowingMe }));
  store.select((state) => state.settings.isFollowingMe, (isOn) => followButton.setAttribute("aria-pressed", isOn ? "true" : "false"));

  const startSensors = async () => {
    alerter.unlock();
    sensors.gps.start();
    await sensors.wakeLock.enable();
    await sensors.orientation.start();
  };
  startButton.addEventListener("click", () => void startSensors());
  gpsChip.addEventListener("click", () => (store.get().sensors.gps === "accorde" ? sensors.gps.restart() : void startSensors()));
  compassChip.addEventListener("click", () => (store.get().sensors.orientation === "accorde" ? calibration.open() : void startSensors()));

  let isVirtual = readFlag(VIRTUAL_SDR_KEY);
  const renderSdr = () => {
    sdrButton.textContent = isVirtual ? "Détacher le SDR virtuel" : "SDR virtuel";
    sdrButton.setAttribute("aria-pressed", isVirtual ? "true" : "false");
  };
  sdrButton.addEventListener("click", () => {
    isVirtual = !isVirtual;
    writeFlag(VIRTUAL_SDR_KEY, isVirtual);
    const phoneNodeId = store.get().selfNodeId;
    connection.control(isVirtual ? { action: "attachVirtualSdr", phoneNodeId, antenna: "directive" } : { action: "detachVirtualSdr", phoneNodeId });
    renderSdr();
  });
  renderSdr();
  store.select(
    (state) => state.connection,
    (status) => {
      if (status === "ouvert" && isVirtual) connection.control({ action: "attachVirtualSdr", phoneNodeId: store.get().selfNodeId, antenna: "directive" });
    },
  );

  const renderSensors = (state: AppState) => {
    const { gps, orientation, gpsError } = state.sensors;
    gpsChip.dataset.etat = gps;
    compassChip.dataset.etat = orientation;
    setText(gpsChip, gps === "accorde" && state.pose ? `GPS ±${formatDistance(state.pose.accM)}` : `GPS ${PERMISSION_TEXT[gps]}`);
    setText(compassChip, orientation === "accorde" && state.aim ? `Cap ±${formatDeg(state.aim.spreadDeg)}` : `Cap ${PERMISSION_TEXT[orientation]}`);
    gpsChip.title = gpsError ?? "";
    startButton.hidden = gps === "accorde" && orientation === "accorde";
  };

  const renderGonio = (state: AppState) => {
    const guidance = computeGuidance(state);
    const signal = readSignal(state);
    const heading = state.aim?.aimAzimuthDeg ?? null;
    const spread = guidance.distanceM && guidance.uncertaintyM ? (Math.atan2(guidance.uncertaintyM, guidance.distanceM) * 180) / Math.PI : 20;
    dial.update({ headingDeg: heading, targetDeg: guidance.bearingDeg, targetSpreadDeg: spread, isPrecise: guidance.isPrecise });
    if (isDialOnly) tape.update(heading, guidance.bearingDeg);
    gonio.dataset.cible = guidance.track ? (guidance.turnDeg !== null && Math.abs(guidance.turnDeg) <= 10 ? "devant" : "oui") : "non";
    setText(signalValue, signal.rssiDb === null ? "--" : Math.round(signal.rssiDb).toString());
    setText(signalUnit, signal.rssiDb === null ? "dB" : `dB  SNR ${Math.round(signal.snrDb ?? 0)}`);
    setText(signalMode, signal.rssiDb !== null && signal.node ? MODE_LABELS[signal.node.mode] : "sans radio");
    signalMode.classList.toggle("absent", signal.rssiDb === null);
    const lit = Math.round((signal.level ?? 0) * SEGMENTS);
    meter.querySelectorAll("i").forEach((segment, index) => segment.classList.toggle("on", index < lit));
    setText(instruction, guidance.instruction);
    setText(detail, guidance.detail);
    const aim = state.aim;
    setText(elevation, aim ? `Visée ${formatAzimuth(aim.aimAzimuthDeg)}°  ${aim.aimElevationDeg >= 0 ? "▲" : "▼"} ${formatDeg(Math.abs(aim.aimElevationDeg))}  ${state.settings.aimAxis === "top" ? "haut" : "dos"}` : "Boussole inactive");
  };

  store.subscribe((state, previous) => {
    if (state.sensors !== previous.sensors || state.pose !== previous.pose || state.aim !== previous.aim) renderSensors(state);
    if (state.server !== previous.server || state.aim !== previous.aim || state.pose !== previous.pose || state.feeds !== previous.feeds) renderGonio(state);
  });
  renderSensors(store.get());
  renderGonio(store.get());
}

function readFlag(key: string): boolean {
  try {
    return sessionStorage.getItem(key) === "1";
  } catch {
    return false;
  }
}

function writeFlag(key: string, value: boolean): void {
  try {
    sessionStorage.setItem(key, value ? "1" : "0");
  } catch {
    return;
  }
}
