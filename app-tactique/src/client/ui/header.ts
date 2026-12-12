import type { AppState, AppStore, Version, View } from "../state/appState.ts";
import { h, markSegment, segmented, setText } from "./dom.ts";
import { formatMs } from "./format.ts";

export const VERSION_LABELS: Record<Version, string> = { jour: "Jour", nuit: "Nuit" };
export const VIEW_LABELS: Record<View, string> = { operateur: "Opérateur", commandement: "Commandement" };

export function navigateTo(patch: { version?: Version; view?: View }): void {
  const url = new URL(location.href);
  if (patch.version) url.searchParams.set("version", patch.version);
  if (patch.view) url.searchParams.set("vue", patch.view);
  location.assign(url.toString());
}

export function versionSwitch(store: AppStore): HTMLElement {
  const group = segmented<Version>(
    "Version de l'interface",
    (Object.keys(VERSION_LABELS) as Version[]).map((value) => ({ value, text: VERSION_LABELS[value] })),
    store.get().settings.version,
    (value) => navigateTo({ version: value }),
  );
  group.classList.add("versions");
  store.select((state) => state.settings.version, (value) => markSegment(group, value));
  return group;
}

export function viewSwitch(store: AppStore): HTMLElement {
  const group = segmented<View>(
    "Vue",
    (Object.keys(VIEW_LABELS) as View[]).map((value) => ({ value, text: VIEW_LABELS[value] })),
    store.get().settings.view,
    (value) => navigateTo({ view: value }),
  );
  group.classList.add("vues");
  return group;
}

export function connectionBadge(store: AppStore): HTMLElement {
  const dot = h("i", { class: "voyant", "aria-hidden": "true" });
  const label = h("span", { class: "etat-texte" });
  const clock = h("span", { class: "etat-horloge" });
  const badge = h("div", { class: "etat-liaison", role: "status", "aria-live": "polite" }, dot, label, clock);
  const render = (state: AppState) => {
    badge.dataset.etat = state.connection;
    const replay = state.server?.replay?.isReplaying ? " en rejeu" : "";
    const text =
      state.connection === "ouvert" ? `Liaison${replay}` : state.connection === "connexion" ? "Connexion" : `Coupé, nouvel essai ${Math.round((state.reconnectInMs ?? 0) / 1000)} s`;
    setText(label, text);
    setText(clock, state.clock ? `horloge ${formatMs(state.clock.offsetMs)}` : "");
  };
  store.subscribe((state, previous) => {
    if (state.connection !== previous.connection || state.clock !== previous.clock || state.server?.replay?.isReplaying !== previous.server?.replay?.isReplaying) render(state);
  });
  render(store.get());
  return badge;
}
