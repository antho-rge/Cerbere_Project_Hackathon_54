import { describeOffAxis } from "../../shared/cameraGeometry.ts";
import { CAMERA_HFOV_RANGE, CAMERA_RANGE_M_RANGE, normalizeHeading } from "../../shared/cameraInput.ts";
import type { CameraPost } from "../../shared/protocol.ts";
import type { AppState, AppStore } from "../state/appState.ts";
import type { CameraControl } from "../state/cameraControl.ts";
import { CAMERA_FOV_PRESETS, cameraStatusText, cameraWatchers, displayedCamera, type CameraPatch, type CameraWatcher } from "../state/cameras.ts";
import { formatLatLon, parseCoordinates } from "../state/coordinates.ts";
import { h, setText } from "./dom.ts";
import { formatClock } from "./format.ts";

export type CameraSheetActions = {
  back: () => void;
  focus: (camera: CameraPost) => void;
  openTrack: (trackId: string) => void;
};

type Fields = {
  name: HTMLInputElement;
  position: HTMLInputElement;
  positionHelp: HTMLElement;
  heading: HTMLInputElement;
  headingSlider: HTMLInputElement;
  hfov: HTMLInputElement;
  range: HTMLInputElement;
  height: HTMLInputElement;
  note: HTMLInputElement;
};

export function cameraSheet(store: AppStore, control: CameraControl, actions: CameraSheetActions): HTMLElement {
  const fields = buildFields();
  const title = h("h2", {});
  const identifier = h("span", { class: "mono" });
  const status = h("em", {});
  const watchersSection = h("section", { class: "detail-rubrique camera-dans-le-champ", hidden: true });
  const presets = CAMERA_FOV_PRESETS.map((preset) => {
    const button = h("button", { type: "button", "data-champ": preset.hfovDeg }, `${preset.label} ${preset.hfovDeg}°`);
    button.addEventListener("click", () => commit({ hfovDeg: preset.hfovDeg }));
    return button;
  });
  const updated = h("p", { class: "aide" });
  const removeButton = h("button", { type: "button", class: "danger" }, "Retirer la caméra");
  const focusButton = h("button", { type: "button" }, "Centrer la carte");
  const element = h(
    "article",
    { class: "detail-piste detail-camera", "aria-label": "Fiche de la caméra", hidden: true },
    h("button", { type: "button", class: "retour", onclick: actions.back }, "Retour"),
    h("header", { class: "detail-entete" }, h("div", { class: "detail-titre" }, title, h("p", {}, identifier, status))),
    h("div", { class: "fiche-actions" }, focusButton),
    watchersSection,
    h(
      "section",
      { class: "detail-rubrique camera-reglages" },
      h("h3", {}, "Réglage"),
      field("Nom", fields.name),
      field("Position", fields.position),
      fields.positionHelp,
      field("Azimut", fields.heading, "°"),
      h("div", { class: "curseur camera-curseur" }, fields.headingSlider),
      field("Angle de champ", fields.hfov, "°"),
      h("div", { class: "rangee camera-presets" }, ...presets),
      field("Portée", fields.range, "m"),
      field("Hauteur", fields.height, "m"),
      field("Note", fields.note),
      h("p", { class: "aide" }, "Sur la carte, la poignée au bout de l'axe tourne le champ et change sa portée. Le repère se déplace en le faisant glisser une fois la caméra choisie."),
      updated,
    ),
    h("section", { class: "detail-rubrique" }, removeButton),
  );
  let shown: CameraPost | null = null;
  let lastWatchersKey = "";

  const commit = (patch: CameraPatch) => {
    if (shown) control.commit(shown.cameraId, patch);
  };

  focusButton.addEventListener("click", () => shown && actions.focus(shown));
  removeButton.addEventListener("click", () => {
    if (shown && window.confirm(`Retirer la caméra « ${shown.name} » ? Sa position et son orientation seront perdues.`)) control.remove(shown.cameraId);
  });
  fields.name.addEventListener("change", () => {
    const name = fields.name.value.trim();
    if (name.length > 0) commit({ name: name.slice(0, 40) });
    else if (shown) fields.name.value = shown.name;
  });
  fields.position.addEventListener("change", () => {
    const point = parseCoordinates(fields.position.value);
    fields.position.setAttribute("aria-invalid", point ? "false" : "true");
    fields.positionHelp.textContent = point ? "" : "Coordonnées illisibles : 48.811149, 7.837998 ou 48°48'40.55\"N 7°50'15.63\"E";
    if (point) commit(point);
  });
  fields.heading.addEventListener("change", () => {
    const value = Number(fields.heading.value.replace(",", "."));
    if (fields.heading.value.trim() === "") return commit({ headingDeg: null });
    if (Number.isFinite(value)) commit({ headingDeg: round1(normalizeHeading(value)) });
  });
  fields.headingSlider.addEventListener("input", () => {
    if (shown) control.hold(shown.cameraId, { headingDeg: Number(fields.headingSlider.value) });
  });
  fields.headingSlider.addEventListener("change", () => commit({ headingDeg: Number(fields.headingSlider.value) }));
  fields.hfov.addEventListener("change", () => commitNumber(fields.hfov, CAMERA_HFOV_RANGE, (hfovDeg) => commit({ hfovDeg })));
  fields.range.addEventListener("change", () => commitNumber(fields.range, CAMERA_RANGE_M_RANGE, (rangeM) => commit({ rangeM: Math.round(rangeM) })));
  fields.height.addEventListener("change", () => {
    const text = fields.height.value.trim().replace(",", ".");
    if (text === "") return commit({ heightM: null });
    const value = Number(text);
    if (Number.isFinite(value) && value >= -100 && value <= 1000) commit({ heightM: round1(value) });
  });
  fields.note.addEventListener("change", () => {
    const note = fields.note.value.trim().slice(0, 160);
    commit({ note: note.length > 0 ? note : null });
  });

  const render = (state: AppState) => {
    const camera = displayedCamera(state, state.selectedCameraId);
    element.hidden = camera === null;
    if (!camera) {
      shown = null;
      return;
    }
    const isNew = shown?.cameraId !== camera.cameraId;
    shown = camera;
    const watchers = cameraWatchers(state.server?.tracks ?? []).get(camera.cameraId) ?? [];
    const isActive = watchers.length > 0;
    element.classList.toggle("actif", isActive);
    setText(title, camera.name);
    setText(identifier, camera.cameraId);
    setText(status, cameraStatusText(camera, watchers) || "au repos");
    status.dataset.statut = isActive ? "actif" : camera.headingDeg === null ? "a-regler" : "repos";
    setText(updated, `Modifiée à ${formatClock(camera.updatedT)}.`);
    fill(fields.name, camera.name, isNew);
    fill(fields.position, formatLatLon(camera), isNew);
    fill(fields.heading, camera.headingDeg === null ? "" : String(camera.headingDeg), isNew);
    fill(fields.headingSlider, String(camera.headingDeg ?? 0), isNew);
    fields.headingSlider.classList.toggle("sans-valeur", camera.headingDeg === null);
    fill(fields.hfov, String(camera.hfovDeg), isNew);
    fill(fields.range, String(Math.round(camera.rangeM)), isNew);
    fill(fields.height, camera.heightM === null ? "" : String(camera.heightM), isNew);
    fill(fields.note, camera.note ?? "", isNew);
    if (isNew) {
      fields.positionHelp.textContent = "";
      fields.position.removeAttribute("aria-invalid");
    }
    for (const preset of presets) preset.setAttribute("aria-pressed", Number(preset.dataset.champ) === camera.hfovDeg ? "true" : "false");
    const watchersKey = JSON.stringify(watchers);
    if (watchersKey !== lastWatchersKey || isNew) {
      lastWatchersKey = watchersKey;
      renderWatchers(watchersSection, watchers, actions.openTrack);
    }
  };
  store.subscribe((state, previous) => {
    if (state.server !== previous.server || state.selectedCameraId !== previous.selectedCameraId || state.cameraPreview !== previous.cameraPreview) render(state);
  });
  render(store.get());
  return element;
}

function renderWatchers(section: HTMLElement, watchers: readonly CameraWatcher[], openTrack: (trackId: string) => void): void {
  section.hidden = watchers.length === 0;
  if (watchers.length === 0) {
    section.replaceChildren();
    return;
  }
  section.replaceChildren(
    h("h3", {}, "Dans le champ"),
    h("p", { class: "camera-a-recuperer" }, "Vidéo à récupérer"),
    h(
      "ul",
      { class: "releves" },
      ...watchers.map((watcher) =>
        h(
          "li",
          {},
          h("button", { type: "button", class: "lien", onclick: () => openTrack(watcher.trackId) }, `Piste ${watcher.trackId}`),
          h("span", {}, `à ${watcher.distanceM} m, ${describeOffAxis(watcher.offAxisDeg)}`),
        ),
      ),
    ),
  );
}

function buildFields(): Fields {
  const number = (step: string, min: number, max: number) => h("input", { type: "number", inputmode: "decimal", step, min, max });
  return {
    name: h("input", { type: "text", maxlength: 40, autocomplete: "off" }),
    position: h("input", { type: "text", autocomplete: "off", spellcheck: "false", inputmode: "text" }),
    positionHelp: h("p", { class: "aide camera-erreur", "aria-live": "polite" }),
    heading: number("0.1", 0, 359.9),
    headingSlider: h("input", { type: "range", min: 0, max: 359.9, step: 0.1, "aria-label": "Azimut" }),
    hfov: number("1", CAMERA_HFOV_RANGE.min, CAMERA_HFOV_RANGE.max),
    range: number("5", CAMERA_RANGE_M_RANGE.min, CAMERA_RANGE_M_RANGE.max),
    height: number("0.1", -100, 1000),
    note: h("input", { type: "text", maxlength: 160, autocomplete: "off" }),
  };
}

function field(label: string, input: HTMLInputElement, unit = ""): HTMLElement {
  return h("label", { class: "champ" }, h("span", {}, label), input, h("small", { class: "unite" }, unit));
}

function fill(input: HTMLInputElement, value: string, isForced: boolean): void {
  if (!isForced && document.activeElement === input) return;
  if (input.value !== value) input.value = value;
}

function commitNumber(input: HTMLInputElement, bounds: { min: number; max: number }, apply: (value: number) => void): void {
  const value = Number(input.value.replace(",", "."));
  if (!Number.isFinite(value) || input.value.trim() === "") return;
  apply(Math.min(bounds.max, Math.max(bounds.min, value)));
}

function round1(value: number): number {
  return Math.round(value * 10) / 10;
}
