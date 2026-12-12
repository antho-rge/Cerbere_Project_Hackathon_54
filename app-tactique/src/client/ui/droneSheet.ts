import { formatMhz } from "../../shared/bands.ts";
import type { DroneRecord } from "../../shared/protocol.ts";
import type { Connection } from "../net/connection.ts";
import { selectedDrone, type AppState, type AppStore } from "../state/appState.ts";
import { loadCatalogue } from "../state/catalogue.ts";
import { identifierList, sourceTags } from "../state/droneRegistry.ts";
import { catalogueSection } from "./catalogueSection.ts";
import { h } from "./dom.ts";
import { formatAge, formatCoordinates, formatStamp } from "./format.ts";
import { positionText } from "./droneRegister.ts";
import { droneVisual, visualKey } from "./droneVisual.ts";

export type DroneSheetActions = {
  showOnMap: (drone: DroneRecord) => void;
  launchTask: (drone: DroneRecord) => void;
};

function facts(drone: DroneRecord, state: AppState): HTMLElement {
  const names = new Map((state.server?.nodes ?? []).map((node) => [node.nodeId, node.name]));
  const nowT = state.server?.t ?? Date.now();
  const rows: [string, string, boolean][] = [
    ["Première vue", formatStamp(drone.firstSeenT, nowT), true],
    ["Dernière vue", `${formatStamp(drone.lastSeenT, nowT)}, ${formatAge(Math.max(0, nowT - drone.lastSeenT))}`, true],
    ["Constructeur", drone.vendor ?? "inconnu", false],
    ["Modèle", drone.model ?? "inconnu", false],
    ["Protocole", drone.protocolId ?? "non identifié", true],
    ["Confiance", `${Math.round(drone.confidence * 100)} %`, true],
    ...identifierList(drone).map((item): [string, string, boolean] => [item.label, item.value, true]),
    ["Sources", sourceTags(drone).join(", ") || "aucune", false],
    ["Vu par", drone.seenBy.map((id) => names.get(id) ?? id).join(", ") || "personne", false],
    ["Pistes", drone.trackIds.join(", ") || "aucune", true],
    ["Position", positionText(drone), true],
  ];
  if (drone.position) rows.push(["Coordonnées", formatCoordinates(drone.position.lat, drone.position.lon), true]);
  if (drone.pilot) rows.push(["Pilote", formatCoordinates(drone.pilot.lat, drone.pilot.lon), true]);
  const earlierMacs = previousMacs(drone);
  if (earlierMacs.length > 0) rows.push(["Adresses passées", earlierMacs.join(", "), true]);
  if (drone.bandHz) rows.push(["Bande", formatMhz(drone.bandHz), true]);
  return h("dl", { class: "fiche-faits" }, ...rows.flatMap(([label, value, isMono]) => [h("dt", {}, label), h("dd", { class: isMono ? "mono" : null }, value)]));
}

function previousMacs(drone: DroneRecord): string[] {
  return [...(drone.macs ?? [])].reverse().filter((mac) => mac !== drone.identifiers.mac);
}

function renameForm(drone: DroneRecord, connection: Connection): HTMLElement {
  const input = h("input", { type: "text", value: drone.name, maxlength: 60, "aria-label": "Nouveau nom", autocomplete: "off" });
  const note = h("span", { class: "aide", role: "status" });
  const form = h("form", { class: "renommer" }, input, h("button", { type: "submit" }, "Renommer"), note);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const name = input.value.trim();
    if (!name || name === drone.name) return;
    const isSent = connection.control({ action: "renameDrone", droneId: drone.droneId, name });
    note.textContent = isSent ? "Nom envoyé" : "Liaison coupée, nom non envoyé";
  });
  return form;
}

export function droneSheet(store: AppStore, connection: Connection, actions: DroneSheetActions): HTMLElement {
  const root = h("section", { class: "fiche-drone", "aria-label": "Fiche du drone", "aria-live": "polite" });
  const catalogueHost = h("div", { class: "fiche-catalogue" });
  let shownId: string | null = null;
  let lastKey: string | null = null;
  let shownVisual = "";
  const visualHost = h("div", { class: "fiche-visuel" });
  const showButton = h("button", { type: "button" }, "Voir sur la carte");
  const taskButton = h("button", { type: "button", class: "principal" }, "Lancer une tâche sur ce drone");
  showButton.addEventListener("click", () => {
    const drone = selectedDrone(store.get());
    if (drone) actions.showOnMap(drone);
  });
  taskButton.addEventListener("click", () => {
    const drone = selectedDrone(store.get());
    if (drone) actions.launchTask(drone);
  });

  const renderCatalogue = (drone: DroneRecord) => {
    catalogueHost.replaceChildren(h("p", { class: "aide" }, "Lecture du catalogue…"));
    const identity = shownId;
    void loadCatalogue().then((load) => {
      if (shownId !== identity) return;
      catalogueHost.replaceChildren(catalogueSection(drone.protocolId, load));
    });
  };

  const render = (state: AppState) => {
    const drone = selectedDrone(state);
    const nowT = state.server?.t ?? Date.now();
    const key = drone ? JSON.stringify([drone, Math.round(nowT / 5000)]) : "";
    if (key === lastKey) return;
    lastKey = key;
    if (!drone) {
      shownId = null;
      root.replaceChildren(h("p", { class: "vide" }, "Choisis un drone dans le registre pour voir sa fiche : identité, position, protocole et faiblesses connues."));
      return;
    }
    const identity = `${drone.droneId}|${drone.protocolId}`;
    const isNew = shownId !== identity;
    shownId = identity;
    const header = h(
      "header",
      { class: "fiche-entete", "data-etat": drone.status },
      h("h2", {}, drone.name || drone.droneId),
      h("p", { class: "mono" }, `${drone.droneId}  ${drone.status}${drone.isSimulated ? "  simulé" : ""}`),
    );
    const hints = { vendor: drone.vendor, model: drone.model, protocolId: drone.protocolId };
    const nextVisual = visualKey(hints);
    if (nextVisual !== shownVisual || isNew) {
      shownVisual = nextVisual;
      visualHost.replaceChildren(droneVisual(hints, "fiche"));
    }
    const suspect = drone.isSuspect ? h("p", { class: "fiche-suspect" }, "Suspect : la position annoncée ne colle pas à la mesure.") : h("span", { hidden: true });
    if (!isNew) {
      showButton.disabled = !drone.position;
      root.querySelector(".fiche-entete")?.replaceWith(header);
      root.querySelector(".fiche-suspect, .fiche-entete + span")?.replaceWith(suspect);
      root.querySelector(".fiche-faits")?.replaceWith(facts(drone, state));
      return;
    }
    showButton.disabled = !drone.position;
    root.replaceChildren(visualHost, header, suspect, h("div", { class: "fiche-actions" }, showButton, taskButton), facts(drone, state), renameForm(drone, connection), catalogueHost);
    renderCatalogue(drone);
  };
  store.subscribe((state, previous) => {
    if (state.server !== previous.server || state.selectedDroneId !== previous.selectedDroneId) render(state);
  });
  render(store.get());
  return root;
}
