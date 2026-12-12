import type { HistorySeries, SeriesPoint } from "../state/trackDetail.ts";
import { formatClock, formatDistance } from "./format.ts";

const SVG_NS = "http://www.w3.org/2000/svg";
const WIDTH = 352;
const PANE_HEIGHT = 74;
const GAP = 26;
const LEFT = 34;
const RIGHT = 74;
const DASHES = ["", "5 3", "1.5 2.5", "8 3 2 3", "3 3"];

type Pane = { title: string; domain: [number, number]; pick: (index: number) => SeriesPoint[]; format: (value: number) => string; isInverted: boolean };

function svgElement<K extends keyof SVGElementTagNameMap>(tag: K, attributes: Record<string, string | number>): SVGElementTagNameMap[K] {
  const element = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, String(value));
  return element;
}

function text(x: number, y: number, content: string, className: string, anchor = "start"): SVGTextElement {
  const element = svgElement("text", { x, y, class: className, "text-anchor": anchor });
  element.textContent = content;
  return element;
}

function drawPane(svg: SVGSVGElement, pane: Pane, series: HistorySeries, top: number, names: (nodeId: string) => string): void {
  const [low, high] = pane.domain;
  const span = Math.max(1, series.t1 - series.t0);
  const x = (t: number) => LEFT + ((t - series.t0) / span) * (WIDTH - LEFT - RIGHT);
  const y = (value: number) => {
    const ratio = (value - low) / (high - low);
    return top + (pane.isInverted ? ratio : 1 - ratio) * PANE_HEIGHT;
  };
  svg.append(text(0, top - 8, pane.title, "courbe-titre"));
  svg.append(svgElement("line", { x1: LEFT, x2: WIDTH - RIGHT, y1: top + PANE_HEIGHT, y2: top + PANE_HEIGHT, class: "courbe-axe" }));
  svg.append(svgElement("line", { x1: LEFT, x2: WIDTH - RIGHT, y1: top, y2: top, class: "courbe-grille" }));
  svg.append(text(LEFT - 4, top + 4, pane.format(pane.isInverted ? low : high), "courbe-borne", "end"));
  svg.append(text(LEFT - 4, top + PANE_HEIGHT, pane.format(pane.isInverted ? high : low), "courbe-borne", "end"));
  const labels: { y: number; text: string }[] = [];
  series.nodes.forEach((node, index) => {
    const points = pane.pick(index);
    if (points.length === 0) return;
    const path = points.map((point, order) => `${order === 0 ? "M" : "L"}${x(point.t).toFixed(1)} ${y(point.value).toFixed(1)}`).join("");
    const dash = DASHES[index % DASHES.length]!;
    svg.append(svgElement("path", { d: path, class: "courbe-trace", ...(dash ? { "stroke-dasharray": dash } : {}) }));
    const last = points[points.length - 1]!;
    if (points.length === 1) svg.append(svgElement("circle", { cx: x(last.t), cy: y(last.value), r: 2, class: "courbe-point" }));
    labels.push({ y: y(last.value), text: `${names(node.nodeId)} ${pane.format(last.value)}` });
  });
  labels.sort((a, b) => a.y - b.y);
  let floor = top - 4;
  for (const label of labels) {
    const placed = Math.max(label.y + 3, floor + 11);
    floor = placed;
    svg.append(text(WIDTH - RIGHT + 6, Math.min(placed, top + PANE_HEIGHT + 10), label.text, "courbe-etiquette"));
  }
}

export function historyChart(series: HistorySeries, names: (nodeId: string) => string): SVGSVGElement {
  const panes: Pane[] = [];
  if (series.rssi) panes.push({ title: "Niveau reçu, dB", domain: series.rssi, pick: (index) => series.nodes[index]!.rssi, format: (value) => `${Math.round(value)}`, isInverted: false });
  if (series.range) panes.push({ title: "Distance estimée au poste", domain: [0, series.range[1] * 1.1], pick: (index) => series.nodes[index]!.range, format: (value) => formatDistance(value), isInverted: false });
  const height = panes.length * (PANE_HEIGHT + GAP) + 18;
  const svg = svgElement("svg", { viewBox: `0 0 ${WIDTH} ${height}`, class: "courbes", role: "img" });
  svg.setAttribute("aria-label", `Évolution de ${series.nodes.length} poste${series.nodes.length > 1 ? "s" : ""} entre ${formatClock(series.t0)} et ${formatClock(series.t1)}`);
  panes.forEach((pane, index) => drawPane(svg, pane, series, GAP + index * (PANE_HEIGHT + GAP), names));
  svg.append(text(LEFT, height - 2, formatClock(series.t0), "courbe-borne"));
  svg.append(text(WIDTH - RIGHT, height - 2, formatClock(series.t1), "courbe-borne", "end"));
  return svg;
}
