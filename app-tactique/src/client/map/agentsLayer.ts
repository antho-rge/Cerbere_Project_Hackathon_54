import type { Feature } from "geojson";
import type { NodeState } from "../../shared/protocol.ts";
import type { AppState, AppStore } from "../state/appState.ts";
import { freshnessOf, isLongLost, MODE_LABELS, signalBars, formatDeg } from "../ui/format.ts";
import { classSymbol } from "../ui/symbols.ts";
import { classOf, CLASS_LABELS, isRetiredClass, POSE_ONLY_LABEL } from "../state/agentClasses.ts";
import { isDirective, relativeRange } from "../../shared/antenna.ts";
import { antennaAim } from "./antennaAim.ts";
import { circlePolygon, collection, feature, polarPolygon, rayLine } from "./geometry.ts";
import type { MapView, Overlay } from "./mapView.ts";
import { MarkerSet } from "./markerSet.ts";
import { paletteFor } from "./palette.ts";
import { LABEL_CLASS } from "./labelDeclutter.ts";
import { antennaNameOf, markerNameOf } from "../state/capturePoint.ts";
import { formatClock, formatDistance } from "../ui/format.ts";

const SOURCE = "agents-geo";
const OMNI_REFERENCE_RANGE_M = 70;
const AIM_LINE_MARGIN = 1.15;

export const agentsOverlay: Overlay = {
  sources: [SOURCE],
  layers: (version) => {
    const palette = paletteFor(version);
    return [
      {
        id: "agents-precision",
        type: "fill",
        source: SOURCE,
        filter: ["==", ["get", "role"], "precision"],
        paint: { "fill-color": palette.hydro, "fill-opacity": 0.06 },
      },
      {
        id: "agents-precision-bord",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "precision"],
        paint: { "line-color": palette.hydro, "line-width": 0.75, "line-dasharray": [2, 3], "line-opacity": 0.6 },
      },
      {
        id: "agents-diagramme",
        type: "fill",
        source: SOURCE,
        filter: ["==", ["get", "role"], "diagramme"],
        paint: {
          "fill-color": palette.hydro,
          "fill-opacity": ["case", ["get", "isStale"], 0.02, ["get", "isSelf"], 0.1, 0.05],
        },
      },
      {
        id: "agents-diagramme-bord",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "diagramme"],
        paint: { "line-color": palette.hydro, "line-width": 0.75, "line-opacity": ["case", ["get", "isStale"], 0.2, 0.55] },
      },
      {
        id: "agents-visee",
        type: "line",
        source: SOURCE,
        filter: ["==", ["get", "role"], "visee"],
        paint: { "line-color": palette.hydro, "line-width": 1, "line-opacity": ["case", ["get", "isStale"], 0.25, 0.75] },
      },
    ];
  },
};

export type AgentsOptions = {
  canDrag: (node: NodeState) => boolean;
  onDrag: (node: NodeState, lat: number, lon: number) => void;
  onSelect: (node: NodeState) => void;
};

type AgentData = { node: NodeState; radio: NodeState | null; isSelf: boolean; isSelected: boolean; everyone: readonly NodeState[] };

export class AgentsLayer {
  private readonly markers: MarkerSet<AgentData>;

  constructor(private readonly view: MapView, store: AppStore, options: AgentsOptions) {
    view.addOverlay(agentsOverlay);
    this.markers = new MarkerSet<AgentData>(view.map, {
      create: () => createAgentElement(),
      update: updateAgentElement,
      position: ({ node }) => (node.lat !== null && node.lon !== null ? [node.lon, node.lat] : null),
      draggable: ({ node }) => options.canDrag(node),
      onDragEnd: ({ node }, lngLat) => options.onDrag(node, lngLat.lat, lngLat.lng),
      onClick: ({ node }) => options.onSelect(node),
    });
    store.subscribe((state, previous) => {
      if (state.server !== previous.server || state.selectedNodeId !== previous.selectedNodeId || state.settings !== previous.settings) {
        this.render(state);
      }
    });
    this.render(store.get());
  }

  private render(state: AppState): void {
    const visible = (state.server?.nodes ?? []).filter((node) => node.kind !== "ui" && !isLongLost(node));
    const visibleIds = new Set(visible.map((node) => node.nodeId));
    const radioByHost = new Map<string, NodeState>();
    const isRidingHost = (node: NodeState) => Boolean(node.pairedWith && visibleIds.has(node.pairedWith) && !node.capturePoint);
    for (const node of visible) if (isRidingHost(node)) radioByHost.set(node.pairedWith!, node);
    const nodes = visible.filter((node) => !isRidingHost(node));
    const features: Feature[] = [];
    for (const node of nodes) {
      if (node.lat === null || node.lon === null) continue;
      const isStale = freshnessOf(node) !== "frais";
      const isSelf = node.nodeId === state.selfNodeId;
      if (node.accM && node.accM > 3) features.push(feature(circlePolygon(node.lat, node.lon, Math.min(node.accM, 400)), { role: "precision" }));
      features.push(...antennaFeatures(node, radioByHost.get(node.nodeId) ?? node, node.lat, node.lon, { isStale, isSelf }));
    }
    this.view.setData(SOURCE, collection(features));
    this.markers.sync(
      nodes.map((node) => ({ id: node.nodeId, data: { node, radio: radioByHost.get(node.nodeId) ?? null, isSelf: node.nodeId === state.selfNodeId, isSelected: node.nodeId === state.selectedNodeId, everyone: state.server?.nodes ?? [] } })),
    );
  }
}

function antennaFeatures(host: NodeState, radio: NodeState, lat: number, lon: number, flags: { isStale: boolean; isSelf: boolean }): Feature[] {
  const { antenna, azimuthDeg: azimuth } = antennaAim(host, radio);
  const rangeAtM = (offBoresightDeg: number) => OMNI_REFERENCE_RANGE_M * relativeRange(antenna, offBoresightDeg);
  if (!isDirective(antenna)) return [feature(circlePolygon(lat, lon, rangeAtM(0)), { role: "diagramme", ...flags })];
  if (azimuth === null) return [];
  return [
    feature(polarPolygon(lat, lon, azimuth, rangeAtM), { role: "diagramme", ...flags }),
    feature(rayLine(lat, lon, azimuth, rangeAtM(0) * AIM_LINE_MARGIN), { role: "visee", isStale: flags.isStale }),
  ];
}

function createAgentElement(): HTMLElement {
  const root = document.createElement("div");
  root.className = "agent";
  root.setAttribute("role", "button");
  root.tabIndex = 0;
  root.insertAdjacentHTML(
    "beforeend",
    `<div class="agent-etiquette ${LABEL_CLASS}"><b class="agent-nom"></b><span class="agent-mode"></span><span class="agent-point"></span><span class="agent-elev"></span><span class="agent-age"></span></div><div class="agent-signal" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></div>`,
  );
  return root;
}

function updateAgentElement(element: HTMLElement, data: AgentData): void {
  const { node } = data;
  const radio = data.radio ?? node;
  const freshness = freshnessOf(node);
  const isSimulated = node.isSimulated === true || node.kind === "sim";
  const agentClass = classOf(node) ?? (data.radio ? classOf(data.radio) : null);
  const symbolKey = `${agentClass ?? node.kind}:${isSimulated}`;
  if (element.dataset.symbole !== symbolKey) {
    element.dataset.symbole = symbolKey;
    element.querySelector(".symbole-agent")?.remove();
    element.prepend(classSymbol(agentClass, node.kind, isSimulated));
  }
  element.classList.toggle("en-retrait", isRetiredClass(agentClass));
  element.dataset.fraicheur = freshness;
  element.dataset.mode = radio.mode;
  element.classList.toggle("moi", data.isSelf);
  element.classList.toggle("choisi", data.isSelected);
  element.setAttribute("aria-label", `${node.name}, ${agentClass ? CLASS_LABELS[agentClass] : POSE_ONLY_LABEL}${data.radio ? `, avec ${data.radio.name}` : ""}, mode ${MODE_LABELS[radio.mode]}`);
  setText(element, ".agent-nom", data.isSelf ? `${node.name} (moi)` : node.name);
  setText(element, ".agent-mode", data.radio ? `SDR ${MODE_LABELS[radio.mode]}` : MODE_LABELS[radio.mode]);
  const pitch = node.pitchDeg;
  const elevation = pitch === null || Math.abs(pitch) < 5 ? "" : `${pitch > 0 ? "▲" : "▼"}${formatDeg(Math.abs(pitch))}`;
  setText(element, ".agent-elev", elevation);
  setText(element, ".agent-age", freshness === "frais" ? "" : freshness === "perdu" ? "PERDU" : `+${Math.round(node.lastSeenMs / 1000)} s`);
  setText(element, ".agent-point", capturePointLabel(node, data.everyone));
  const bars = signalBars(radio);
  element.querySelectorAll<HTMLElement>(".agent-signal i").forEach((bar, index) => bar.classList.toggle("on", index < bars));
}

function capturePointLabel(node: NodeState, everyone: readonly NodeState[]): string {
  const point = node.capturePoint;
  if (!point) return "";
  const precision = point.accM ? ` ±${formatDistance(point.accM)}` : "";
  const antenna = antennaNameOf(point);
  return `⌖ ${point.name}${precision}${antenna ? ` · ${antenna}` : ""} · ${markerNameOf(point, everyone)} ${formatClock(point.markedT)}`;
}

function setText(root: HTMLElement, selector: string, text: string): void {
  const target = root.querySelector<HTMLElement>(selector);
  if (target && target.textContent !== text) target.textContent = text;
}
