import type { AnnouncedDrone } from "../../shared/protocol.ts";
import { aircraftText, flightText, gapText } from "../map/announcedModel.ts";
import type { AppState, AppStore } from "../state/appState.ts";
import { h } from "./dom.ts";
import { formatAge } from "./format.ts";

function verdict(drone: AnnouncedDrone): { text: string; level: "suspect" | "coherent" | "seul" } {
  if (drone.isSuspect) return { text: "Suspect : la position annoncée ne colle pas à la mesure", level: "suspect" };
  if (drone.gapM !== null) return { text: "Cohérent avec la mesure", level: "coherent" };
  return { text: "Annonce seule, aucune mesure pour la vérifier", level: "seul" };
}

export function announcedList(store: AppStore, onFocus: (drone: AnnouncedDrone) => void): HTMLElement {
  const list = h("ol", { class: "annonces" });
  const empty = h("p", { class: "vide" }, "Aucun drone ne s'annonce. Les annonces Remote ID apparaissent ici dès qu'un téléphone ou un PC les capte.");
  const root = h("section", { class: "panneau", "aria-label": "Annonces Remote ID" }, list, empty);
  let lastKey = "";
  const render = (state: AppState) => {
    const announced = state.server?.announced ?? [];
    const key = JSON.stringify(announced.map((d) => [d.uasId, d.vendor, d.model, d.gapM === null ? null : Math.round(d.gapM / 10), d.isSuspect, d.seenBy.length, Math.round(d.lastSeenMs / 5000), d.drone?.heightM]));
    if (key === lastKey) return;
    lastKey = key;
    empty.hidden = announced.length > 0;
    const names = new Map((state.server?.nodes ?? []).map((node) => [node.nodeId, node.name]));
    list.replaceChildren(
      ...[...announced]
        .sort((a, b) => Number(b.isSuspect) - Number(a.isSuspect))
        .map((drone) => {
          const status = verdict(drone);
          const aircraft = aircraftText(drone);
          const item = h(
            "li",
            { "data-verdict": status.level, tabindex: 0 },
            h("div", { class: "annonce-titre" }, h("b", { class: "mono" }, drone.uasId), h("em", {}, drone.transports.join(", ") || "transport inconnu")),
            h("p", { class: "annonce-verdict" }, status.text),
            h(
              "dl",
              {},
              aircraft ? h("dt", {}, "Appareil") : null,
              aircraft ? h("dd", {}, aircraft) : null,
              h("dt", {}, "Vol"),
              h("dd", {}, flightText(drone)),
              h("dt", {}, "Écart"),
              h("dd", {}, gapText(drone)),
              h("dt", {}, "Pilote"),
              h("dd", {}, drone.pilot ? `position ${drone.pilot.source ?? "annoncée"}` : "non annoncé"),
              drone.operatorId ? h("dt", {}, "Exploitant") : null,
              drone.operatorId ? h("dd", { class: "mono" }, drone.operatorId) : null,
              h("dt", {}, "Capté par"),
              h("dd", {}, drone.seenBy.map((sighting) => `${names.get(sighting.nodeId) ?? sighting.nodeId} ${Math.round(sighting.rssiDb)} dBm`).join(", ") || "personne"),
              h("dt", {}, "Contact"),
              h("dd", {}, formatAge(drone.lastSeenMs)),
            ),
          );
          const select = () => onFocus(drone);
          item.addEventListener("click", select);
          item.addEventListener("keydown", (event) => {
            if (event.key === "Enter") select();
          });
          return item;
        }),
    );
  };
  store.subscribe((state, previous) => {
    if (state.server !== previous.server) render(state);
  });
  render(store.get());
  return root;
}
