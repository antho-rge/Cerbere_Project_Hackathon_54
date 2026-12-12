import { CAMERA_DEFAULT_HFOV_DEG, type CameraPost } from "../../shared/protocol.ts";
import type { AppState, AppStore } from "../state/appState.ts";
import type { CameraControl } from "../state/cameraControl.ts";
import { CAMERA_FOV_PRESETS, cameraStatusText, cameraWatchers, displayedCameras, type CameraWatcher } from "../state/cameras.ts";
import { formatLatLon, parseCoordinates, type LatLon } from "../state/coordinates.ts";
import { h, setText } from "./dom.ts";
import { formatDeg } from "./format.ts";

export type CameraSectionActions = {
  open: (camera: CameraPost) => void;
  placeOnMap: () => void;
};

export function cameraSection(store: AppStore, control: CameraControl, actions: CameraSectionActions): HTMLElement {
  const count = h("small", {});
  const body = h("tbody", {});
  const table = h(
    "table",
    { class: "tableau effectif-table cameras-table" },
    h("thead", {}, h("tr", {}, h("th", {}, "Caméra"), h("th", {}, "Orientation"), h("th", {}, "Position"), h("th", {}, "Dans le champ"))),
    body,
  );
  const empty = h("p", { class: "vide" }, "Aucune caméra. Ajoute les téléphones de l'équipe vidéo pour voir leur champ sur la carte et savoir quelle vidéo récupérer.");
  const form = additionForm(store, control, actions);
  const addButton = h("button", { type: "button", class: "principal", "aria-expanded": "false" }, "Ajouter une caméra");
  addButton.addEventListener("click", () => {
    form.hidden = !form.hidden;
    addButton.setAttribute("aria-expanded", form.hidden ? "false" : "true");
    if (!form.hidden) form.querySelector<HTMLInputElement>("input")?.focus();
  });
  const root = h(
    "section",
    { class: "groupe-agents cameras", "aria-label": "Caméras" },
    h("h3", { class: "groupe-titre" }, h("span", {}, "Caméras"), count),
    table,
    empty,
    h("div", { class: "cameras-ajout" }, addButton, form),
  );
  let lastKey = "";

  const render = (state: AppState) => {
    const cameras = displayedCameras(state);
    const watchers = cameraWatchers(state.server?.tracks ?? []);
    const key = JSON.stringify([cameras.map((camera) => [camera.cameraId, camera.name, camera.headingDeg, camera.hfovDeg, camera.rangeM, camera.lat.toFixed(6), camera.lon.toFixed(6)]), [...watchers.entries()].map(([id, list]) => [id, list.length]), state.selectedCameraId]);
    if (key === lastKey) return;
    lastKey = key;
    setText(count, cameras.length > 0 ? String(cameras.length) : "");
    table.hidden = cameras.length === 0;
    empty.hidden = cameras.length > 0;
    body.replaceChildren(...cameras.map((camera) => cameraRow(camera, watchers.get(camera.cameraId) ?? [], camera.cameraId === state.selectedCameraId, actions.open)));
  };
  store.subscribe((state, previous) => {
    if (state.server !== previous.server || state.selectedCameraId !== previous.selectedCameraId || state.cameraPreview !== previous.cameraPreview) render(state);
  });
  render(store.get());
  return root;
}

function cameraRow(camera: CameraPost, watchers: readonly CameraWatcher[], isSelected: boolean, open: (camera: CameraPost) => void): HTMLElement {
  const isActive = watchers.length > 0;
  const status = cameraStatusText(camera, watchers);
  const orientation = camera.headingDeg === null ? "à régler" : `azimut ${formatDeg(camera.headingDeg, 1)}`;
  const row = h(
    "tr",
    { tabindex: 0, "aria-selected": isSelected ? "true" : "false", "data-etat": isActive ? "actif" : camera.headingDeg === null ? "a-regler" : "repos" },
    h("td", { class: "agent-identite camera-identite" }, h("b", {}, camera.name), h("small", { class: "mono identifiant" }, camera.cameraId)),
    h("td", {}, h("span", {}, orientation), h("small", {}, `champ ${formatDeg(camera.hfovDeg)}, portée ${Math.round(camera.rangeM)} m${camera.heightM !== null ? `, à ${formatHeight(camera.heightM)}` : ""}`)),
    h("td", { class: "mono" }, formatLatLon(camera)),
    h("td", { class: "camera-etat-cellule" }, isActive ? h("b", {}, status) : h("span", {}, status || "aucune piste")),
  );
  row.addEventListener("click", () => open(camera));
  row.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      open(camera);
    }
  });
  return row;
}

function additionForm(store: AppStore, control: CameraControl, actions: CameraSectionActions): HTMLElement {
  const name = h("input", { type: "text", maxlength: 40, autocomplete: "off", placeholder: "iPhone 15" });
  const coordinates = h("input", { type: "text", autocomplete: "off", spellcheck: "false", placeholder: "48.811149, 7.837998 ou 48°48'40.55\"N 7°50'15.63\"E" });
  const height = h("input", { type: "number", inputmode: "decimal", step: "0.1", min: -100, max: 1000, placeholder: "1,2" });
  const reading = h("p", { class: "aide camera-lecture", "aria-live": "polite" }, "Colle les coordonnées notées par l'équipe vidéo, en degrés décimaux ou en degrés, minutes, secondes.");
  let hfovDeg: number = CAMERA_DEFAULT_HFOV_DEG;
  const presets = CAMERA_FOV_PRESETS.map((preset) => {
    const button = h("button", { type: "button", "aria-pressed": preset.hfovDeg === hfovDeg ? "true" : "false" }, `${preset.label} ${preset.hfovDeg}°`);
    button.addEventListener("click", () => {
      hfovDeg = preset.hfovDeg;
      presets.forEach((other, index) => other.setAttribute("aria-pressed", CAMERA_FOV_PRESETS[index]!.hfovDeg === hfovDeg ? "true" : "false"));
    });
    return button;
  });
  const addHere = h("button", { type: "button", class: "principal", disabled: true }, "Ajouter à ces coordonnées");
  const placeButton = h("button", { type: "button", disabled: true }, "Placer en touchant la carte");
  const form = h(
    "div",
    { class: "camera-formulaire", hidden: true },
    h("label", { class: "champ" }, h("span", {}, "Nom"), name, h("small", { class: "unite" })),
    h("label", { class: "champ" }, h("span", {}, "Coordonnées"), coordinates, h("small", { class: "unite" })),
    reading,
    h("label", { class: "champ" }, h("span", {}, "Hauteur"), height, h("small", { class: "unite" }, "m")),
    h("div", { class: "rangee camera-presets" }, ...presets),
    h("div", { class: "rangee camera-boutons" }, addHere, placeButton),
  );
  let point: LatLon | null = null;

  const heightValue = (): number | null => {
    const value = Number(height.value.replace(",", "."));
    return height.value.trim() !== "" && Number.isFinite(value) ? value : null;
  };
  const refresh = () => {
    const hasName = name.value.trim().length > 0;
    point = parseCoordinates(coordinates.value);
    const hasText = coordinates.value.trim().length > 0;
    coordinates.setAttribute("aria-invalid", hasText && !point ? "true" : "false");
    reading.textContent = !hasText
      ? "Colle les coordonnées notées par l'équipe vidéo, en degrés décimaux ou en degrés, minutes, secondes."
      : point
        ? `Lu : ${formatLatLon(point)}`
        : "Coordonnées illisibles. Exemples : 48.811149, 7.837998 ou 48 48 40.55, 7 50 15.63";
    addHere.disabled = !hasName || !point;
    placeButton.disabled = !hasName;
  };
  const reset = () => {
    name.value = "";
    coordinates.value = "";
    height.value = "";
    refresh();
  };
  name.addEventListener("input", refresh);
  coordinates.addEventListener("input", refresh);
  addHere.addEventListener("click", () => {
    if (!point) return;
    control.create({ name: name.value.trim(), lat: point.lat, lon: point.lon, heightM: heightValue(), hfovDeg });
    reset();
  });
  placeButton.addEventListener("click", () => {
    store.set({ cameraPlacement: { name: name.value.trim(), heightM: heightValue(), hfovDeg } });
    reset();
    actions.placeOnMap();
  });
  return form;
}

function formatHeight(meters: number): string {
  return `${String(Math.round(meters * 10) / 10).replace(".", ",")} m`;
}
