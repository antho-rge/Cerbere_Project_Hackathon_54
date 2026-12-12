import type { DroneRecord } from "../../shared/protocol.ts";
import type { Connection } from "../net/connection.ts";
import { drones, type AppState, type AppStore } from "../state/appState.ts";
import {
  EMPTY_FILTER,
  identifierList,
  registryView,
  sessionSpan,
  SORT_LABELS,
  sourceTags,
  spanFractions,
  type DroneFilter,
  type DroneSort,
  type TimeSpan,
} from "../state/droneRegistry.ts";
import { h, markSegment, segmented } from "./dom.ts";
import { formatDistance, formatStamp } from "./format.ts";
import { droneVisual } from "./droneVisual.ts";

const SORTS = Object.keys(SORT_LABELS) as DroneSort[];

export function positionText(drone: DroneRecord): string {
  const position = drone.position;
  if (!position) return "inconnue";
  return position.cepM !== null ? `${position.kind} ±${formatDistance(position.cepM)}` : position.kind;
}

function timeCell(drone: DroneRecord, span: TimeSpan | null, nowT: number): HTMLElement {
  const fractions = span ? spanFractions(drone, span) : { left: 0, width: 1 };
  const bar = h("span", { class: "bande-temps", "aria-hidden": "true" }, h("i", { style: `left:${(fractions.left * 100).toFixed(2)}%;width:${(fractions.width * 100).toFixed(2)}%` }));
  return h(
    "td",
    { class: "vu" },
    h("time", { class: "derniere", datetime: new Date(drone.lastSeenT).toISOString() }, formatStamp(drone.lastSeenT, nowT)),
    h("time", { class: "premiere", datetime: new Date(drone.firstSeenT).toISOString() }, `depuis ${formatStamp(drone.firstSeenT, nowT)}`),
    bar,
  );
}

function droneRow(drone: DroneRecord, span: TimeSpan | null, nowT: number, isSelected: boolean, onOpen: (drone: DroneRecord) => void): HTMLElement {
  const identifiers = identifierList(drone);
  const row = h(
    "tr",
    { "data-etat": drone.status, "data-suspect": drone.isSuspect ? "oui" : "non", "aria-selected": isSelected ? "true" : "false", tabindex: 0 },
    timeCell(drone, span, nowT),
    h(
      "td",
      { class: "drone" },
      droneVisual({ vendor: drone.vendor, model: drone.model, protocolId: drone.protocolId }, "vignette"),
      h("b", {}, drone.name || drone.droneId),
      drone.model || drone.vendor ? h("small", { class: "modele" }, [drone.vendor, drone.model].filter(Boolean).join(" ")) : null,
      h("small", { class: "mono" }, drone.protocolId ?? "protocole inconnu"),
      ...identifiers.map((item) => h("small", { class: "mono identifiant" }, h("span", {}, item.label), ` ${item.value}`)),
    ),
    h(
      "td",
      { class: "etat" },
      h("span", { class: "pastille-etat" }, drone.status),
      drone.isSuspect ? h("strong", { class: "pastille-suspect" }, "suspect") : null,
    ),
    h("td", { class: "sources" }, h("span", {}, sourceTags(drone).join(", ") || "aucune"), h("small", {}, `${drone.seenBy.length} nœud${drone.seenBy.length > 1 ? "s" : ""}`)),
    h("td", { class: "position mono" }, positionText(drone)),
    h("td", { class: "num faiblesses", title: "Faiblesses publiques connues pour ce protocole" }, drone.weaknessCount > 0 ? String(drone.weaknessCount) : "0"),
  );
  row.addEventListener("click", () => onOpen(drone));
  row.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onOpen(drone);
    }
  });
  return row;
}

export function droneRegister(store: AppStore, connection: Connection, onOpen: (drone: DroneRecord) => void): HTMLElement {
  let sort: DroneSort = "derniere";
  let filter: DroneFilter = { ...EMPTY_FILTER };
  let lastKey = "";

  const search = h("input", { type: "search", class: "filtre-texte", placeholder: "Nom, n° de série, MAC, SSID", "aria-label": "Filtrer les drones" });
  const activeOnly = h("input", { type: "checkbox" });
  const suspectOnly = h("input", { type: "checkbox" });
  const sortControl = segmented<DroneSort>("Trier par", SORTS.map((value) => ({ value, text: SORT_LABELS[value] })), sort, (value) => {
    sort = value;
    markSegment(sortControl, value);
    rerender();
  });
  sortControl.classList.add("tri");
  const count = h("p", { class: "registre-compte", role: "status" });
  const body = h("tbody");
  const table = h(
    "table",
    { class: "registre" },
    h(
      "thead",
      {},
      h("tr", {}, h("th", {}, "Vu"), h("th", {}, "Drone"), h("th", {}, "État"), h("th", {}, "Sources"), h("th", {}, "Position"), h("th", { class: "num", title: "Faiblesses connues" }, "Faibl.")),
    ),
    body,
  );
  const empty = h("p", { class: "vide" });
  const clear = clearControl(store, connection);
  const root = h(
    "section",
    { class: "registre-feuille", "aria-label": "Registre des drones" },
    h(
      "header",
      { class: "registre-entete" },
      h("h2", {}, "Registre des drones"),
      count,
      clear,
    ),
    h(
      "div",
      { class: "registre-filtres" },
      search,
      h("label", { class: "case" }, activeOnly, "Actifs seulement"),
      h("label", { class: "case" }, suspectOnly, "Suspects seulement"),
      h("div", { class: "tri-ligne" }, h("span", { class: "aide" }, "Trier par"), sortControl),
    ),
    table,
    empty,
  );

  const readFilter = () => {
    filter = { text: search.value, isActiveOnly: activeOnly.checked, isSuspectOnly: suspectOnly.checked };
    rerender();
  };
  search.addEventListener("input", readFilter);
  activeOnly.addEventListener("change", readFilter);
  suspectOnly.addEventListener("change", readFilter);

  const render = (state: AppState) => {
    const all = drones(state);
    const nowT = state.server?.t ?? Date.now();
    const shown = registryView(all, sort, filter);
    const key = JSON.stringify([sort, filter, state.selectedDroneId, Math.round(nowT / 5000), shown.map((d) => [d.droneId, d.lastSeenT, d.status, d.name, d.isSuspect, d.position?.cepM, d.seenBy.length, d.weaknessCount, d.vendor, d.model])]);
    if (key === lastKey) return;
    lastKey = key;
    const actives = all.filter((drone) => drone.status === "actif").length;
    count.textContent = all.length === 0 ? "" : `${all.length} drone${all.length > 1 ? "s" : ""}, ${actives} actif${actives > 1 ? "s" : ""}${shown.length !== all.length ? `, ${shown.length} affiché${shown.length > 1 ? "s" : ""}` : ""}`;
    clear.hidden = all.length === 0;
    table.hidden = shown.length === 0;
    empty.hidden = shown.length > 0;
    empty.textContent = !state.server
      ? "En attente de l'état du serveur."
      : all.length === 0
        ? !state.server.drones
          ? "Le serveur n'envoie pas encore le registre. Il apparaîtra ici dès qu'il le tiendra."
          : "Aucun drone vu depuis le démarrage. Chaque drone détecté, annoncé ou mesuré, s'inscrit ici avec son heure."
        : "Aucun drone ne correspond au filtre.";
    const span = sessionSpan(all, nowT);
    body.replaceChildren(...shown.map((drone) => droneRow(drone, span, nowT, drone.droneId === state.selectedDroneId, onOpen)));
  };
  const rerender = () => {
    lastKey = "";
    render(store.get());
  };
  store.subscribe((state, previous) => {
    if (state.server !== previous.server || state.selectedDroneId !== previous.selectedDroneId) render(state);
  });
  render(store.get());
  return root;
}

function clearControl(store: AppStore, connection: Connection): HTMLElement {
  const ask = h("button", { type: "button", class: "danger discret" }, "Vider le registre");
  const confirm = h("button", { type: "button", class: "danger" }, "Confirmer");
  const cancel = h("button", { type: "button" }, "Annuler");
  const question = h("span", { class: "question" });
  const confirmRow = h("div", { class: "confirmation", role: "alertdialog", "aria-label": "Confirmer l'effacement", hidden: true }, question, confirm, cancel);
  const root = h("div", { class: "vider" }, ask, confirmRow);
  const setAsking = (isAsking: boolean) => {
    ask.hidden = isAsking;
    confirmRow.hidden = !isAsking;
    if (isAsking) {
      const total = drones(store.get()).length;
      question.textContent = `Effacer les ${total} drones du registre, y compris sur le disque du serveur ?`;
      cancel.focus();
    }
  };
  ask.addEventListener("click", () => setAsking(true));
  cancel.addEventListener("click", () => {
    setAsking(false);
    ask.focus();
  });
  confirm.addEventListener("click", () => {
    const isSent = connection.control({ action: "clearDrones" });
    setAsking(false);
    ask.textContent = isSent ? "Demande envoyée" : "Liaison coupée, rien n'est effacé";
    setTimeout(() => (ask.textContent = "Vider le registre"), 3000);
    if (isSent) store.set({ selectedDroneId: null });
  });
  return root;
}
