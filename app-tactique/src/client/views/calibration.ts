import { bearingDeg, signedAngleDiffDeg } from "../../shared/geo.ts";
import type { AimAxis } from "../../shared/protocol.ts";
import type { AppStore, OrientationSource } from "../state/appState.ts";
import { updateSettings } from "../state/appState.ts";
import { slider } from "../ui/controls.ts";
import { h, markSegment, segmented, setText } from "../ui/dom.ts";
import { formatAzimuth, formatDeg } from "../ui/format.ts";

const SOURCE_TEXT: Record<OrientationSource, string> = {
  aucune: "aucune",
  "absolute-sensor": "capteur d'orientation absolue (Android)",
  deviceorientationabsolute: "événement d'orientation absolue",
  "ios-compass": "boussole iOS",
  simulee: "orientation simulée",
};

const AXIS_HELP: Record<AimAxis, string> = {
  top: "Le haut du téléphone pointe la cible, écran vers le ciel ou vers toi. Bon pour marcher.",
  back: "Le dos du téléphone (l'appareil photo) vise la cible, comme pour une photo. Bon pour viser haut.",
};

export function calibrationDialog(store: AppStore): { dialog: HTMLDialogElement; open: () => void } {
  const readings = h("dl", { class: "mesures" });
  const quality = h("p", { class: "qualite", role: "status" });
  const axisHelp = h("p", { class: "aide" });
  const axis = segmented<AimAxis>(
    "Axe de visée",
    [
      { value: "top", text: "Haut du téléphone" },
      { value: "back", text: "Dos du téléphone" },
    ],
    store.get().settings.aimAxis,
    (value) => updateSettings(store, { aimAxis: value }),
  );
  const smoothing = slider({ label: "Lissage", min: 0, max: 4, step: 1, value: store.get().settings.smoothing, onCommit: (value) => updateSettings(store, { smoothing: value }) });
  const offset = slider({ label: "Correction manuelle du nord", min: -30, max: 30, step: 0.5, value: store.get().settings.headingOffsetDeg, unit: "°", digits: 1, onCommit: (value) => updateSettings(store, { headingOffsetDeg: value }) });
  const landmarkList = h("div", { class: "reperes" });
  const dialog = h(
    "dialog",
    { class: "feuille-dialogue calibration", "aria-label": "Calibration de la boussole" },
    h("h2", {}, "Calibration"),
    h(
      "figure",
      { class: "huit" },
      svgFigureEight(),
      h("figcaption", {}, "Loin du métal et des voitures, décris trois fois un 8 dans l'air avec le téléphone, en le tournant sur lui-même."),
    ),
    readings,
    quality,
    h("h3", {}, "Axe de visée"),
    axis,
    axisHelp,
    smoothing.element,
    h("h3", {}, "Aligner sur un repère connu"),
    h("p", { class: "aide" }, "Vise un nœud que tu vois, puis appuie sur son nom : l'écart est corrigé."),
    landmarkList,
    offset.element,
    h("form", { method: "dialog" }, h("button", { type: "submit", class: "principal" }, "Terminé")),
  );

  const render = () => {
    const state = store.get();
    const aim = state.aim;
    markSegment(axis, state.settings.aimAxis);
    setText(axisHelp, AXIS_HELP[state.settings.aimAxis]);
    offset.setValue(state.settings.headingOffsetDeg);
    readings.replaceChildren(
      h("dt", {}, "Source"),
      h("dd", {}, SOURCE_TEXT[state.sensors.orientationSource]),
      h("dt", {}, "Azimut de visée"),
      h("dd", { class: "mono" }, aim ? `${formatAzimuth(aim.aimAzimuthDeg)}°` : "---"),
      h("dt", {}, "Élévation"),
      h("dd", { class: "mono" }, aim ? formatDeg(aim.aimElevationDeg) : "--"),
      h("dt", {}, "Roulis"),
      h("dd", { class: "mono" }, aim ? formatDeg(aim.rollDeg) : "--"),
      h("dt", {}, "Déclinaison"),
      h("dd", { class: "mono" }, aim ? `${formatDeg(aim.declinationDeg, 1)} ajoutée` : "--"),
    );
    const spread = aim?.spreadDeg ?? null;
    quality.dataset.niveau = spread === null ? "inconnu" : spread < 4 ? "bon" : spread < 12 ? "moyen" : "mauvais";
    setText(quality, spread === null ? "Aucune mesure d'orientation." : spread < 4 ? `Stable (±${formatDeg(spread)}).` : spread < 12 ? `Moyen (±${formatDeg(spread)}). Refais le 8.` : `Instable (±${formatDeg(spread)}). Éloigne-toi du métal et refais le 8.`);
  };

  const renderLandmarks = () => {
    const state = store.get();
    const pose = state.pose;
    const candidates = (state.server?.nodes ?? []).filter((node) => node.nodeId !== state.selfNodeId && node.lat !== null && node.lon !== null).slice(0, 6);
    if (!pose || candidates.length === 0) {
      landmarkList.replaceChildren(h("p", { class: "aide" }, pose ? "Aucun nœud positionné à viser." : "Il faut ta position GPS."));
      return;
    }
    landmarkList.replaceChildren(
      ...candidates.map((node) => {
        const target = bearingDeg(pose.lat, pose.lon, node.lat!, node.lon!);
        return h(
          "button",
          {
            type: "button",
            onclick: () => {
              const aim = store.get().aim;
              if (!aim) return;
              const correction = signedAngleDiffDeg(target, aim.aimAzimuthDeg);
              const next = Math.max(-30, Math.min(30, store.get().settings.headingOffsetDeg + correction));
              updateSettings(store, { headingOffsetDeg: Math.round(next * 2) / 2 });
            },
          },
          `${node.name} au ${formatAzimuth(target)}°`,
        );
      }),
    );
  };

  store.subscribe((state, previous) => {
    if (!dialog.open) return;
    if (state.aim !== previous.aim || state.settings !== previous.settings || state.sensors !== previous.sensors) render();
  });
  document.body.append(dialog);
  return {
    dialog,
    open: () => {
      render();
      renderLandmarks();
      dialog.showModal();
    },
  };
}

function svgFigureEight(): SVGSVGElement {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 200 90");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = '<path class="huit-trace" d="M100 45c30-40 80-40 80 0s-50 40-80 0-80-40-80 0 50 40 80 0" /><rect class="huit-tel" x="-8" y="-15" width="16" height="30" rx="2" />';
  return svg;
}
