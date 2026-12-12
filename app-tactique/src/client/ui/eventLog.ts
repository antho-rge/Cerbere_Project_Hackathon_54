import type { AppStore } from "../state/appState.ts";
import { LEVEL_TEXT } from "../state/journal.ts";
import { h } from "./dom.ts";
import { formatClock } from "./format.ts";

const SHOWN = 60;

export type EventLogActions = { openAll: () => void };

export function eventLog(store: AppStore, actions: EventLogActions): HTMLElement {
  const list = h("ol", { class: "journal", "aria-live": "polite" });
  const empty = h("p", { class: "vide" }, "Journal vide : les détections, alertes et changements de poste s'inscriront ici.");
  const all = h("button", { type: "button", class: "journal-tout", onclick: actions.openAll }, "Ouvrir le journal complet, avec filtres et export");
  const root = h("section", { class: "panneau", "aria-label": "Journal récent" }, all, list, empty);
  let lastKey = "";
  store.subscribe((state) => {
    const events = state.server?.events ?? [];
    const last = events[events.length - 1];
    const key = `${events.length}:${last?.t}:${last?.text}`;
    if (key === lastKey) return;
    lastKey = key;
    empty.hidden = events.length > 0;
    list.replaceChildren(
      ...events
        .slice(-SHOWN)
        .reverse()
        .map((event) => h("li", { "data-niveau": event.level }, h("time", {}, formatClock(event.t)), h("span", { class: "niveau" }, LEVEL_TEXT[event.level]), h("span", {}, event.text))),
    );
  });
  return root;
}
