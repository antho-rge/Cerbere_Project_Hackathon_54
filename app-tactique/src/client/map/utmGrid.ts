import type { Feature } from "geojson";
import { fromUtm, toMgrs, toUtm } from "../../shared/utm.ts";
import { paletteFor } from "./palette.ts";
import { collection, feature } from "./geometry.ts";
import type { MapView, Overlay } from "./mapView.ts";

const SPACINGS_M = [50, 100, 200, 500, 1000, 2000, 5000, 10000];
const TARGET_LINES = 7;
const SOURCE = "grille";

export const gridOverlay: Overlay = {
  sources: [SOURCE],
  layers: (version) => [
    {
      id: "grille-lignes",
      type: "line",
      source: SOURCE,
      paint: {
        "line-color": paletteFor(version).grid,
        "line-width": ["case", ["get", "isMajor"], 0.6, 0.4],
        "line-opacity": version === "nuit" ? 0.35 : 0.3,
      },
    },
  ],
};

type Label = { text: { head: string; tail: string }; position: number; isMajor: boolean };

export class UtmGrid {
  private readonly top: HTMLElement;
  private readonly left: HTMLElement;
  private readonly corner: HTMLElement;

  constructor(private readonly view: MapView, host: HTMLElement) {
    this.top = document.createElement("div");
    this.top.className = "grille-bord grille-haut";
    this.left = document.createElement("div");
    this.left.className = "grille-bord grille-gauche";
    this.corner = document.createElement("div");
    this.corner.className = "grille-coin";
    host.append(this.top, this.left, this.corner);
    view.addOverlay(gridOverlay);
    const refresh = () => this.refresh();
    view.map.on("moveend", refresh);
    view.map.on("move", refresh);
    view.map.on("resize", refresh);
    view.onStyleReady(refresh);
    refresh();
  }

  private refresh(): void {
    const map = this.view.map;
    const canvas = map.getCanvas();
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (width === 0 || height === 0) return;
    const center = map.getCenter();
    const zone = toUtm(center.lat, center.lng).zone;
    const corners = [map.unproject([0, 0]), map.unproject([width, 0]), map.unproject([0, height]), map.unproject([width, height])].map((point) =>
      toUtm(point.lat, point.lng, zone),
    );
    const minE = Math.min(...corners.map((c) => c.easting));
    const maxE = Math.max(...corners.map((c) => c.easting));
    const minN = Math.min(...corners.map((c) => c.northing));
    const maxN = Math.max(...corners.map((c) => c.northing));
    const spacing = SPACINGS_M.find((step) => (maxE - minE) / step <= TARGET_LINES) ?? 10000;
    const features: Feature[] = [];
    const topLabels: Label[] = [];
    const leftLabels: Label[] = [];
    const isNorth = center.lat >= 0;
    for (let e = Math.ceil(minE / spacing) * spacing; e <= maxE; e += spacing) {
      const a = fromUtm({ zone, isNorth, easting: e, northing: minN - spacing });
      const b = fromUtm({ zone, isNorth, easting: e, northing: maxN + spacing });
      const isMajor = e % (spacing * 5) === 0 || spacing >= 1000;
      features.push(feature({ type: "LineString", coordinates: [[a.lon, a.lat], [b.lon, b.lat]] }, { isMajor }));
      const atTop = map.unproject([width / 2, 0]);
      const topUtm = toUtm(atTop.lat, atTop.lng, zone);
      const point = map.project(toLngLat(fromUtm({ zone, isNorth, easting: e, northing: topUtm.northing })));
      topLabels.push({ text: gridLabel(e, spacing), position: point.x, isMajor });
    }
    for (let n = Math.ceil(minN / spacing) * spacing; n <= maxN; n += spacing) {
      const a = fromUtm({ zone, isNorth, easting: minE - spacing, northing: n });
      const b = fromUtm({ zone, isNorth, easting: maxE + spacing, northing: n });
      const isMajor = n % (spacing * 5) === 0 || spacing >= 1000;
      features.push(feature({ type: "LineString", coordinates: [[a.lon, a.lat], [b.lon, b.lat]] }, { isMajor }));
      const atLeft = map.unproject([0, height / 2]);
      const leftUtm = toUtm(atLeft.lat, atLeft.lng, zone);
      const point = map.project(toLngLat(fromUtm({ zone, isNorth, easting: leftUtm.easting, northing: n })));
      leftLabels.push({ text: gridLabel(n, spacing), position: point.y, isMajor });
    }
    this.view.setData(SOURCE, collection(features));
    renderLabels(this.top, topLabels, "left", width);
    renderLabels(this.left, leftLabels, "top", height);
    this.corner.textContent = `${toMgrs(center.lat, center.lng, 4)}   carreau ${spacing >= 1000 ? `${spacing / 1000} km` : `${spacing} m`}`;
  }
}

function toLngLat(point: { lat: number; lon: number }): [number, number] {
  return [point.lon, point.lat];
}

type GridText = { head: string; tail: string };

function gridLabel(value: number, spacing: number): GridText {
  const km = Math.floor(value / 1000);
  const head = (km % 100).toString().padStart(2, "0");
  if (spacing >= 1000) return { head, tail: "" };
  const digits = spacing >= 100 ? 1 : 2;
  const tail = Math.floor((value % 1000) / 10 ** (3 - digits)).toString().padStart(digits, "0");
  return { head, tail };
}

function renderLabels(host: HTMLElement, labels: Label[], axis: "left" | "top", limit: number): void {
  const visible = labels.filter((label) => label.position > 14 && label.position < limit - 14);
  while (host.children.length < visible.length) host.append(document.createElement("span"));
  while (host.children.length > visible.length) host.lastElementChild?.remove();
  visible.forEach((label, index) => {
    const element = host.children[index] as HTMLElement;
    const key = `${label.text.head}|${label.text.tail}`;
    if (element.dataset.cle !== key) {
      element.dataset.cle = key;
      element.innerHTML = `<b>${label.text.head}</b>${label.text.tail ? `<small>${label.text.tail}</small>` : ""}`;
    }
    element.style[axis] = `${label.position}px`;
    element.classList.toggle("majeur", label.isMajor);
  });
}
