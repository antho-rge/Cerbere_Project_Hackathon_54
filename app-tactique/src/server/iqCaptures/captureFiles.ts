import { existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import type { CaptureRef } from "../../shared/protocol.ts";
import { CAPTURE_ID_PATTERN } from "../../shared/signalAnalysis.ts";
import { refFromMeta, sigmfMeta } from "./sigmf.ts";

export const CAPTURES_FOLDER = "captures";
const META_SUFFIX = ".sigmf-meta";
const DATA_SUFFIX = ".sigmf-data";

export class CaptureFiles {
  readonly directory: string;

  constructor(directory: string) {
    this.directory = directory;
  }

  save(ref: CaptureRef, data: Uint8Array, note: string | null): void {
    mkdirSync(this.directory, { recursive: true });
    writeFileSync(this.dataPath(ref.captureId), data);
    writeFileSync(this.metaPath(ref.captureId), `${JSON.stringify(sigmfMeta(ref, note), null, 2)}\n`);
  }

  rewriteMeta(ref: CaptureRef): void {
    const path = this.metaPath(ref.captureId);
    if (!existsSync(path)) return;
    const previous = JSON.parse(readFileSync(path, "utf8")) as { global?: Record<string, unknown> };
    const note = typeof previous.global?.["core:description"] === "string" ? (previous.global["core:description"] as string) : null;
    writeFileSync(path, `${JSON.stringify(sigmfMeta(ref, note), null, 2)}\n`);
  }

  remove(captureId: string): void {
    rmSync(this.dataPath(captureId), { force: true });
    rmSync(this.metaPath(captureId), { force: true });
  }

  dataPath(captureId: string): string {
    return join(this.directory, `${safeId(captureId)}${DATA_SUFFIX}`);
  }

  metaPath(captureId: string): string {
    return join(this.directory, `${safeId(captureId)}${META_SUFFIX}`);
  }

  load(): CaptureRef[] {
    if (!existsSync(this.directory)) return [];
    const refs: CaptureRef[] = [];
    for (const name of readdirSync(this.directory)) {
      if (!name.endsWith(META_SUFFIX)) continue;
      try {
        const ref = refFromMeta(JSON.parse(readFileSync(join(this.directory, name), "utf8")));
        if (ref && existsSync(this.dataPath(ref.captureId))) refs.push(ref);
      } catch {
        continue;
      }
    }
    return refs.sort((a, b) => a.t - b.t);
  }
}

function safeId(captureId: string): string {
  if (!CAPTURE_ID_PATTERN.test(captureId)) throw new Error(`identifiant d'extrait invalide : ${captureId}`);
  return captureId;
}
