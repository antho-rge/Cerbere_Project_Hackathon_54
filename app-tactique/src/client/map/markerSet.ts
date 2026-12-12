import * as maplibregl from "maplibre-gl";
import type { Map as MlMap, Marker } from "maplibre-gl";

export type MarkerEntry<T> = { marker: Marker; element: HTMLElement; data: T };

export type MarkerSpec<T> = {
  create: (data: T) => HTMLElement;
  update: (element: HTMLElement, data: T) => void;
  position: (data: T) => [number, number] | null;
  draggable?: (data: T) => boolean;
  onDrag?: (data: T, lngLat: { lng: number; lat: number }) => void;
  onDragEnd?: (data: T, lngLat: { lng: number; lat: number }) => void;
  onClick?: (data: T) => void;
};

export class MarkerSet<T> {
  private readonly entries = new Map<string, MarkerEntry<T>>();
  private readonly dragging = new Set<string>();

  constructor(private readonly map: MlMap, private readonly spec: MarkerSpec<T>) {}

  sync(items: { id: string; data: T }[]): void {
    const seen = new Set<string>();
    for (const { id, data } of items) {
      const position = this.spec.position(data);
      if (!position) continue;
      seen.add(id);
      const existing = this.entries.get(id);
      if (existing) {
        existing.data = data;
        this.spec.update(existing.element, data);
        if (!this.dragging.has(id)) existing.marker.setLngLat(position);
        existing.marker.setDraggable(this.spec.draggable?.(data) ?? false);
        continue;
      }
      this.entries.set(id, this.createEntry(id, data, position));
    }
    for (const [id, entry] of this.entries) {
      if (seen.has(id)) continue;
      entry.marker.remove();
      this.entries.delete(id);
    }
  }

  clear(): void {
    for (const entry of this.entries.values()) entry.marker.remove();
    this.entries.clear();
  }

  private createEntry(id: string, data: T, position: [number, number]): MarkerEntry<T> {
    const element = this.spec.create(data);
    this.spec.update(element, data);
    const marker = new maplibregl.Marker({ element, draggable: this.spec.draggable?.(data) ?? false, anchor: "center" })
      .setLngLat(position)
      .addTo(this.map);
    const entry: MarkerEntry<T> = { marker, element, data };
    marker.on("dragstart", () => this.dragging.add(id));
    marker.on("drag", () => this.spec.onDrag?.(entry.data, marker.getLngLat()));
    marker.on("dragend", () => {
      this.dragging.delete(id);
      this.spec.onDragEnd?.(entry.data, marker.getLngLat());
    });
    element.addEventListener("click", (event) => {
      event.stopPropagation();
      this.spec.onClick?.(entry.data);
    });
    return entry;
  }
}
