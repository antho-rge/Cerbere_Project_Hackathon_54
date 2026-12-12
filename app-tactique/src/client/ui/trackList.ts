import { formatMhz } from "../../shared/bands.ts";
import type { DroneRecord, TrackState } from "../../shared/protocol.ts";
import { precisionOf, seenByOf, trackTitle } from "../map/trackPrecision.ts";
import { missingPositionText } from "../map/reportsModel.ts";
import type { AppState, AppStore } from "../state/appState.ts";
import { linkedDrone, motionText } from "../state/trackDetail.ts";
import { h } from "./dom.ts";
import { droneVisual, visualKey } from "./droneVisual.ts";
import { formatDistance } from "./format.ts";
import { trackDetail } from "./trackDetail.ts";

const STATUS_TEXT = { candidate: "à confirmer", confirmed: "confirmée", lost: "perdue" } as const;
const STATUS_ORDER = { confirmed: 0, candidate: 1, lost: 2 } as const;

export type TrackListActions = {
  focus: (track: TrackState) => void;
  launchTask: (track: TrackState) => void;
  openDrone: (drone: DroneRecord) => void;
  openCamera?: (cameraId: string) => void;
};

function statusOf(track: TrackState): keyof typeof STATUS_TEXT {
  return track.status ?? (track.confirmedBy.length >= 2 ? "confirmed" : "candidate");
}

function positionLine(track: TrackState, nameOf: (nodeId: string) => string): string {
  const missing = missingPositionText(track, nameOf);
  if (missing) return missing;
  const estimate = track.estimate!;
  const precision = precisionOf(track);
  if (precision === "non-resolue") return "position non résolue";
  const zone = precision === "precise" ? `±${formatDistance(estimate.cep50M)}` : `zone ±${formatDistance(estimate.cep90M)}`;
  return track.positionSource === "annoncée" ? `position annoncée, mesure ${zone}` : zone;
}

function trackItem(track: TrackState, state: AppState, nameOf: (nodeId: string) => string, onOpen: (track: TrackState) => void): HTMLElement {
  const status = statusOf(track);
  const drone = linkedDrone(track, state.server?.drones ?? []);
  const isWifi = track.source === "wifi-ap" || track.source === "wifi-frame" || Boolean(track.mac);
  const seenBy = seenByOf(track);
  const motion = motionText(track);
  const identity = [track.vendor ?? drone?.vendor, track.model ?? drone?.model].filter(Boolean).join(" ");
  const showTruth = state.settings.showTruth && track.errorM !== null && track.errorM !== undefined;
  const hints = { vendor: track.vendor ?? drone?.vendor ?? null, model: track.model ?? drone?.model ?? null, signature: track.signature, protocolId: drone?.protocolId ?? null };
  const item = h(
    "li",
    { "data-statut": status, tabindex: 0, role: "button", "aria-label": `${trackTitle(track)}, ${STATUS_TEXT[status]}, ouvrir le détail` },
    droneVisual(hints, "vignette"),
    h(
      "div",
      { class: "piste-texte" },
      h("div", { class: "piste-titre" }, h("b", {}, trackTitle(track)), track.label && !isWifi ? h("span", { class: "mono" }, formatMhz(track.freqHz)) : null, h("em", {}, STATUS_TEXT[status])),
      identity && identity !== track.label ? h("p", { class: "piste-identite" }, identity) : null,
      h("p", { class: "piste-ligne" }, positionLine(track, nameOf), motion ? ` · ${motion}` : "", ` · ${seenBy.length} poste${seenBy.length > 1 ? "s" : ""}`),
      track.analysis ? h("p", { class: "piste-analyse" }, track.analysis.label) : null,
      showTruth ? h("p", { class: "piste-verite" }, `Erreur réelle ${formatDistance(track.errorM)}`) : null,
    ),
  );
  item.addEventListener("click", () => onOpen(track));
  item.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onOpen(track);
    }
  });
  return item;
}

function emptyText(state: AppState): string {
  if (!state.server) return "En attente de l'état du serveur.";
  const stations = state.server.nodes.filter((node) => node.kind !== "ui" && node.online !== false).length;
  if (stations === 0) return "Aucun poste en ligne : rien ne peut être détecté. Branche un PC SDR ou un téléphone depuis l'onglet Agents.";
  return `Aucune piste. ${stations} poste${stations > 1 ? "s" : ""} écoute${stations > 1 ? "nt" : ""} les bandes surveillées ; une piste apparaît ici dès la première détection.`;
}

export function trackList(store: AppStore, actions: TrackListActions): HTMLElement {
  const list = h("ol", { class: "pistes" });
  const empty = h("p", { class: "vide" });
  const lostToggle = h("button", { type: "button", class: "perdus-bascule", hidden: true });
  let showLost = false;
  const detail = trackDetail(store, {
    back: () => store.set({ selectedTrackId: null }),
    focus: actions.focus,
    launchTask: actions.launchTask,
    openDrone: actions.openDrone,
    openCamera: actions.openCamera,
  });
  const overview = h("div", { class: "pistes-liste" }, list, empty, lostToggle);
  const root = h("section", { class: "panneau", "aria-label": "Pistes" }, overview, detail.element);
  let lastKey = "";

  const open = (track: TrackState) => {
    store.set({ selectedTrackId: track.trackId, selectedDroneId: null });
    actions.focus(track);
  };
  lostToggle.addEventListener("click", () => {
    showLost = !showLost;
    lastKey = "";
    render(store.get());
  });

  const render = (state: AppState) => {
    const tracks = state.server?.tracks ?? [];
    const selected = tracks.find((track) => track.trackId === state.selectedTrackId) ?? null;
    overview.hidden = selected !== null;
    detail.element.hidden = selected === null;
    if (selected) {
      detail.show(state, selected);
      return;
    }
    detail.hide();
    const names = new Map((state.server?.nodes ?? []).map((node) => [node.nodeId, node.name]));
    const nameOf = (id: string) => names.get(id) ?? id;
    const lost = tracks.filter((track) => statusOf(track) === "lost");
    const shown = tracks.filter((track) => showLost || statusOf(track) !== "lost").sort((a, b) => STATUS_ORDER[statusOf(a)] - STATUS_ORDER[statusOf(b)] || (a.estimate?.cep50M ?? 1e9) - (b.estimate?.cep50M ?? 1e9));
    const emptyMessage = shown.length === 0 ? emptyText(state) : "";
    const key = JSON.stringify([
      emptyMessage,
      showLost,
      state.settings.showTruth,
      shown.map((t) => [t.trackId, t.status, t.positionSource, t.label, t.vendor, t.model, t.analysis?.label, t.estimate ? Math.round(t.estimate.cep50M / 5) : null, t.estimate ? Math.round(t.estimate.cep90M / 5) : null, t.speedMs ? Math.round(t.speedMs) : null, t.courseDeg ? Math.round(t.courseDeg / 10) : null, seenByOf(t).length, t.reports?.length, state.settings.showTruth ? Math.round(t.errorM ?? -1) : 0]),
      shown.map((t) => visualKey({ vendor: t.vendor, model: t.model })),
    ]);
    lostToggle.hidden = lost.length === 0;
    lostToggle.textContent = showLost ? "Masquer les pistes perdues" : `Afficher ${lost.length} piste${lost.length > 1 ? "s" : ""} perdue${lost.length > 1 ? "s" : ""}`;
    if (key === lastKey) return;
    lastKey = key;
    empty.hidden = shown.length > 0;
    empty.textContent = emptyMessage;
    list.replaceChildren(...shown.map((track) => trackItem(track, state, nameOf, open)));
  };
  store.subscribe((state, previous) => {
    if (state.server !== previous.server || state.selectedTrackId !== previous.selectedTrackId || state.settings !== previous.settings) render(state);
  });
  render(store.get());
  return root;
}
