import { ANTENNA_PRESETS } from "../../shared/antenna.ts";
import type { AntennaPreset, CapturePoint, NodeState } from "../../shared/protocol.ts";
import { antennaNameOf, AWAITING_CAPTURE_POINT, isAwaitingCapturePoint, markerNameOf, presetIdOf } from "../state/capturePoint.ts";
import { h } from "./dom.ts";
import { formatClock, formatDistance } from "./format.ts";

export type CapturePointActions = {
  changeAntenna: (point: CapturePoint, preset: AntennaPreset) => void;
  clearCapturePoint: (node: NodeState) => void;
};

export function capturePointLine(node: NodeState, nodes: readonly NodeState[]): HTMLElement | null {
  const point = node.capturePoint;
  if (!point) return isAwaitingCapturePoint(node) ? h("small", { class: "point-capture attente" }, AWAITING_CAPTURE_POINT) : null;
  const precision = point.accM ? ` ±${formatDistance(point.accM)}` : "";
  const antenna = antennaNameOf(point);
  return h(
    "small",
    { class: "point-capture" },
    h("b", {}, `⌖ ${point.name}`),
    `${precision}, marqué par ${markerNameOf(point, nodes)} à ${formatClock(point.markedT)}`,
    antenna ? h("span", { class: "point-antenne" }, `antenne ${antenna}`) : null,
  );
}

export function capturePointControls(node: NodeState, actions: CapturePointActions): HTMLElement | null {
  const point = node.capturePoint;
  if (!point) return null;
  const currentId = presetIdOf(point, ANTENNA_PRESETS);
  const select = h(
    "select",
    { "aria-label": `Antenne de ${node.name}` },
    currentId ? null : h("option", { value: "", selected: true }, antennaNameOf(point) ?? "antenne non précisée"),
    ...ANTENNA_PRESETS.map((preset) => h("option", { value: preset.id, selected: preset.id === currentId }, preset.label)),
  );
  select.addEventListener("change", () => {
    const preset = ANTENNA_PRESETS.find((item) => item.id === select.value);
    if (preset) actions.changeAntenna(point, preset);
  });
  const clear = h("button", { type: "button", class: "discret" }, "Effacer le point");
  clear.addEventListener("click", (event) => {
    event.stopPropagation();
    if (window.confirm(`Effacer le point « ${point.name} » de ${node.name} ? Le poste n'aura plus de position.`)) actions.clearCapturePoint(node);
  });
  const controls = h("div", { class: "point-reglages" }, h("label", {}, "Antenne", select), clear);
  controls.addEventListener("click", (event) => event.stopPropagation());
  return controls;
}
