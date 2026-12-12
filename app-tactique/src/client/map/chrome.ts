import * as maplibregl from "maplibre-gl";
import { centralMeridianDeg, utmZoneOf } from "../../shared/utm.ts";
import { declinationAt } from "../sensors/declination.ts";
import { formatDeg } from "../ui/format.ts";
import { h, setText } from "../ui/dom.ts";
import type { MapView } from "./mapView.ts";

export class NorthArrow {
  readonly element: HTMLElement;
  private readonly rose: SVGElement;
  private readonly magnetic: SVGElement;
  private readonly grid: SVGElement;
  private readonly caption: HTMLElement;

  constructor(private readonly view: MapView) {
    this.element = h("button", { type: "button", class: "nord", title: "Remettre le nord en haut", "aria-label": "Remettre le nord en haut" });
    this.element.innerHTML = `<svg viewBox="0 0 64 80" aria-hidden="true">
      <g class="nord-rose">
        <g class="nord-quadrillage"><path d="M32 70V22" /></g>
        <g class="nord-magnetique"><path d="M32 70V22" /></g>
        <g class="nord-geo"><path d="M32 70V22" /><path class="pointe" d="M32 6l7 16H25z" /></g>
      </g></svg><span class="nord-legende"></span>`;
    this.rose = this.element.querySelector(".nord-rose")!;
    this.magnetic = this.element.querySelector(".nord-magnetique")!;
    this.grid = this.element.querySelector(".nord-quadrillage")!;
    this.caption = this.element.querySelector(".nord-legende")!;
    this.element.addEventListener("click", () => view.map.easeTo({ bearing: 0, duration: 400 }));
    view.map.on("rotate", () => this.refresh());
    view.map.on("moveend", () => this.refresh());
    this.refresh();
  }

  private refresh(): void {
    const map = this.view.map;
    const center = map.getCenter();
    const declination = declinationAt(center.lat, center.lng);
    const convergence = (center.lng - centralMeridianDeg(utmZoneOf(center.lng))) * Math.sin((center.lat * Math.PI) / 180);
    this.rose.setAttribute("transform", `rotate(${-map.getBearing()} 32 40)`);
    this.magnetic.setAttribute("transform", `rotate(${declination * 4} 32 70)`);
    this.grid.setAttribute("transform", `rotate(${convergence * 4} 32 70)`);
    setText(this.caption, `décl. ${formatDeg(Math.abs(declination), 1)} ${declination >= 0 ? "E" : "O"}\nconv. ${formatDeg(Math.abs(convergence), 1)} ${convergence >= 0 ? "E" : "O"}`);
  }
}

export function addScale(view: MapView): void {
  view.map.addControl(new maplibregl.ScaleControl({ maxWidth: 140, unit: "metric" }), "bottom-left");
}
