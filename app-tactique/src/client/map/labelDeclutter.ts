import type { Map as MlMap } from "maplibre-gl";
import { placeLabels, type Box, type LabelItem } from "./labelPlacement.ts";

export const LABEL_CLASS = "etiquette-carte";

const PRIORITIES: readonly [string, number][] = [
  [".menace.en-vue", 100],
  [".menace", 80],
  [".annonce.en-vue", 90],
  [".annonce.suspect", 75],
  [".annonce", 60],
  [".camera.choisi", 58],
  [".agent.choisi", 55],
  [".camera.actif", 52],
  [".agent.moi", 50],
  [".camera", 45],
  [".agent", 40],
  [".pilote-annonce", 20],
];

function priorityOf(marker: HTMLElement): number {
  return PRIORITIES.find(([selector]) => marker.matches(selector))?.[1] ?? 10;
}

export class LabelDeclutter {
  private frame: number | null = null;
  private readonly sizes = new WeakMap<HTMLElement, { w: number; h: number }>();

  constructor(private readonly map: MlMap) {
    map.on("move", () => this.schedule());
    map.on("resize", () => this.schedule());
  }

  schedule(): void {
    if (this.frame !== null) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = null;
      this.run();
    });
  }

  private labelSize(label: HTMLElement): { w: number; h: number } {
    if (label.offsetWidth > 0) {
      const size = { w: label.offsetWidth, h: label.offsetHeight };
      this.sizes.set(label, size);
      return size;
    }
    return this.sizes.get(label) ?? { w: 0, h: 0 };
  }

  private run(): void {
    const container = this.map.getContainer();
    const origin = container.getBoundingClientRect();
    const bounds: Box = { x: 0, y: 0, w: origin.width, h: origin.height };
    const markers = [...container.querySelectorAll<HTMLElement>(".maplibregl-marker")];
    const items: LabelItem[] = [];
    const elements = new Map<string, HTMLElement>();
    const fixed: Box[] = [];
    markers.forEach((marker, index) => {
      const rect = marker.getBoundingClientRect();
      const label = marker.querySelector<HTMLElement>(`:scope > .${LABEL_CLASS}`);
      if (!label) {
        if (rect.width > 0) fixed.push({ x: rect.left - origin.left, y: rect.top - origin.top, w: rect.width, h: rect.height });
        return;
      }
      const size = this.labelSize(label);
      const id = String(index);
      elements.set(id, marker);
      items.push({
        id,
        x: rect.left - origin.left + rect.width / 2,
        y: rect.top - origin.top + rect.height / 2,
        symbolW: rect.width,
        symbolH: rect.height,
        labelW: size.w,
        labelH: size.h,
        priority: priorityOf(marker),
        isMandatory: marker.matches(".en-vue"),
      });
    });
    for (const [id, placement] of placeLabels(items, bounds, fixed)) {
      const marker = elements.get(id);
      if (marker && marker.dataset.place !== placement) marker.dataset.place = placement;
    }
  }
}
