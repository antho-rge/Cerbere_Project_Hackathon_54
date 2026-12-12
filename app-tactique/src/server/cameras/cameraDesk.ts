import type { CameraPost } from "../../shared/protocol.ts";
import type { EventLog } from "../events.ts";
import { CameraBook, type CameraReplacement } from "./cameraBook.ts";
import type { CameraStore } from "./cameraStore.ts";

export type CameraResult = { ok: true; camera: CameraPost } | { ok: false; reason: string };

export class CameraDesk {
  readonly book: CameraBook;

  constructor(
    store: CameraStore | undefined,
    private readonly events: EventLog,
    private readonly now: () => number,
  ) {
    this.book = new CameraBook(store);
  }

  all(): CameraPost[] {
    return this.book.all();
  }

  set(value: unknown, byName: string | null): CameraResult {
    const change = this.book.set(value, this.now());
    if (!change.ok) return change;
    const by = byName ? ` par ${byName}` : "";
    const verb = change.previous ? "modifiée" : "ajoutée";
    this.events.add("info", `Caméra « ${change.camera.name} » ${verb}${by}${headingText(change.camera, change.previous)}`);
    return { ok: true, camera: change.camera };
  }

  remove(cameraId: unknown, byName: string | null): CameraResult {
    const removed = typeof cameraId === "string" ? this.book.remove(cameraId) : null;
    if (!removed) return { ok: false, reason: `caméra inconnue (${String(cameraId)})` };
    this.events.add("info", `Caméra « ${removed.name} » retirée${byName ? ` par ${byName}` : ""}`);
    return { ok: true, camera: removed };
  }

  replaceAll(values: unknown): CameraReplacement {
    const result = this.book.replaceAll(values, this.now());
    if (result.ok) this.events.add("info", `Liste des caméras remplacée : ${result.cameras.length} caméra${result.cameras.length > 1 ? "s" : ""}`);
    return result;
  }
}

function headingText(camera: CameraPost, previous: CameraPost | null): string {
  if (camera.headingDeg === null) return previous?.headingDeg != null ? ", orientation effacée" : "";
  if (previous && previous.headingDeg === camera.headingDeg) return "";
  return `, azimut ${Math.round(camera.headingDeg)}°`;
}
