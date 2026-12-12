import { updateSettings, type AppStore } from "../state/appState.ts";
import { h } from "./dom.ts";
import { announcedDroneSymbol, announcedPilotSymbol, classSymbol, threatSymbol } from "./symbols.ts";

function entry(symbol: Node, text: string): Node[] {
  return [h("dt", {}, symbol), h("dd", {}, text)];
}

function legendItems(): HTMLElement {
  return h(
    "dl",
    { class: "legende-liste" },
    h("dt", { class: "legende-rubrique" }, "Agents"),
    h("dd", { class: "legende-rubrique" }),
    ...entry(classSymbol("phone-wifi", "phone", false), "Téléphone seul, Wi-Fi et Bluetooth"),
    ...entry(classSymbol("pc-wifi", "sdr", false), "PC avec carte Wi-Fi (bande = poste fixe)"),
    ...entry(classSymbol("sdr-wide", "sdr", false), "PC avec HackRF ou RSA306B"),
    ...entry(classSymbol(null, "phone", false), "Téléphone qui donne position et cap"),
    ...entry(classSymbol("phone-wifi", "sim", true), "Cadre tireté : agent simulé"),
    h("dt", { class: "legende-rubrique" }, "Drones"),
    h("dd", { class: "legende-rubrique" }),
    ...entry(threatSymbol("precise"), "Mesuré, position précise"),
    ...entry(threatSymbol("zone"), "Mesuré, zone seulement"),
    ...entry(threatSymbol("non-resolue"), "Mesuré, position non résolue"),
    ...entry(h("i", { class: "pastille trace" }), "Trace : plus pâle, plus ancienne"),
    ...entry(h("i", { class: "pastille vecteur" }), "Cap et vitesse : où il sera dans 20 s"),
    ...entry(h("i", { class: "pastille region-50" }), "Chaleur : région à 50 % de chances"),
    ...entry(h("i", { class: "pastille region-90" }), "Chaleur : région à 90 %, voile plus dense = plus sûr"),
    ...entry(h("i", { class: "pastille secteur" }), "Relèvement : secteur d'incertitude d'un poste"),
    ...entry(h("i", { class: "pastille anneau" }), "Distance estimée depuis un poste"),
    ...entry(announcedDroneSymbol(), "Annoncé par Remote ID"),
    ...entry(announcedPilotSymbol(), "Pilote annoncé, tirets vers son drone"),
    ...entry(h("i", { class: "pastille ecart" }), "Écart annoncé / mesuré"),
    ...entry(h("i", { class: "pastille ecart suspect" }), "Écart suspect : annonce fausse"),
    h("dt", { class: "legende-rubrique" }, "Caméras"),
    h("dd", { class: "legende-rubrique" }),
    ...entry(cameraSymbol("repos"), "Champ de vision, au repos"),
    ...entry(cameraSymbol("actif"), "Piste dans le champ : vidéo à récupérer"),
    ...entry(cameraSymbol("a-regler"), "Orientation à régler"),
    h("dt", { class: "legende-rubrique" }, "Fond"),
    h("dd", { class: "legende-rubrique" }),
    ...entry(h("i", { class: "pastille courbe" }), "Courbes : 5 m, maîtresses 25 m"),
    ...entry(h("i", { class: "pastille quadrillage" }), "Quadrillage UTM, WGS 84"),
  );
}

function cameraSymbol(look: "repos" | "actif" | "a-regler"): HTMLElement {
  const holder = h("span", { "aria-hidden": "true" });
  const field = look === "a-regler" ? '<circle class="a-regler" cx="9" cy="13" r="5.5"/>' : '<path class="champ" d="M9 15 L2.5 2.5 Q9 0.5 15.5 2.5 Z"/>';
  holder.innerHTML = `<svg class="symbole-camera${look === "actif" ? " actif" : ""}" viewBox="0 0 18 18">${field}<circle class="repere" cx="9" cy="${look === "a-regler" ? 13 : 15}" r="2.5"/></svg>`;
  return holder;
}

function camerasSwitch(store: AppStore): HTMLElement {
  const button = h("button", { type: "button", class: "legende-camera discret" });
  button.addEventListener("click", () => updateSettings(store, { showCameras: !store.get().settings.showCameras }));
  store.select(
    (state) => state.settings.showCameras,
    (isShown) => {
      button.textContent = isShown ? "Masquer les caméras" : "Afficher les caméras";
      button.setAttribute("aria-pressed", isShown ? "false" : "true");
    },
  );
  return button;
}

export function legend(store: AppStore): HTMLElement {
  const items = legendItems();
  items.append(h("dt", {}), h("dd", {}, camerasSwitch(store)));
  const toggleButton = h("button", { type: "button", class: "legende-bouton", "aria-expanded": "false" }, "Légende");
  const root = h("div", { class: "legende" }, toggleButton, items);
  const isOpenByDefault = window.matchMedia("(min-width: 1600px)").matches;
  const setOpen = (isOpen: boolean) => {
    root.classList.toggle("ouverte", isOpen);
    toggleButton.setAttribute("aria-expanded", isOpen ? "true" : "false");
  };
  setOpen(isOpenByDefault);
  toggleButton.addEventListener("click", () => setOpen(!root.classList.contains("ouverte")));
  return root;
}
