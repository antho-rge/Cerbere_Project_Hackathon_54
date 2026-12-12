import type { Connection } from "../net/connection.ts";
import { RENDER_LABELS } from "../map/tacticalMap.ts";
import { BASEMAP_LABELS } from "../map/style.ts";
import type { AppStore, Basemap, RenderMode } from "../state/appState.ts";
import { updateSettings } from "../state/appState.ts";
import { select, toggle } from "../ui/controls.ts";
import { h } from "../ui/dom.ts";
import { versionSwitch, viewSwitch } from "../ui/header.ts";
import { qrButton } from "../ui/qr.ts";
import { agentButton } from "../ui/agentButton.ts";
import type { Registration } from "../state/registration.ts";

export function settingsDialog(store: AppStore, connection: Connection, registration: Registration): { dialog: HTMLDialogElement; open: () => void } {
  const settings = store.get().settings;
  const nameInput = h("input", { type: "text", value: settings.name, maxlength: 20, autocomplete: "off", id: "nom-operateur" });
  nameInput.addEventListener("change", () => {
    updateSettings(store, { name: nameInput.value.trim() || settings.name });
    connection.resendHello();
  });
  const dialog = h(
    "dialog",
    { class: "feuille-dialogue reglages", "aria-label": "Réglages" },
    h("h2", {}, "Réglages"),
    h("div", { class: "choix" }, h("label", { for: "nom-operateur" }, "Indicatif"), nameInput),
    h("p", { class: "aide mono" }, `Nœud ${store.get().selfNodeId}`),
    h("h3", {}, "Type d'agent"),
    agentButton(store, registration),
    h("h3", {}, "Version"),
    versionSwitch(store),
    h("h3", {}, "Vue"),
    viewSwitch(store),
    h("h3", {}, "Carte"),
    select<RenderMode>("Rendu des pistes", (Object.keys(RENDER_LABELS) as RenderMode[]).map((value) => ({ value, text: RENDER_LABELS[value] })), settings.render, (value) => updateSettings(store, { render: value })),
    select<Basemap>("Fond", (Object.keys(BASEMAP_LABELS) as Basemap[]).map((value) => ({ value, text: BASEMAP_LABELS[value] })), settings.basemap, (value) => updateSettings(store, { basemap: value })),
    toggle("Suivre ma position", settings.isFollowingMe, (value) => updateSettings(store, { isFollowingMe: value })).element,
    toggle("Son (alerte et bips de signal)", settings.isSoundOn, (value) => updateSettings(store, { isSoundOn: value })).element,
    h("h3", {}, "Partager"),
    qrButton(store),
    h("form", { method: "dialog" }, h("button", { type: "submit", class: "principal" }, "Fermer")),
  );
  document.body.append(dialog);
  return { dialog, open: () => dialog.showModal() };
}
