import type { SpectrumRelayMessage } from "../../shared/protocol.ts";

export const MIN_FRAME_GAP_MS = 100;
export const LAST_FRAME_MAX_AGE_MS = 30_000;

export type SpectrumWatch = { kind: "none" } | { kind: "all" } | { kind: "nodes"; nodeIds: Set<string> };

export const NO_SPECTRUM_WATCH: SpectrumWatch = { kind: "none" };

export function watchOf(nodeIds: string[] | null | undefined): SpectrumWatch {
  if (nodeIds === null || nodeIds === undefined) return { kind: "all" };
  return nodeIds.length === 0 ? NO_SPECTRUM_WATCH : { kind: "nodes", nodeIds: new Set(nodeIds) };
}

export function isWatching(watch: SpectrumWatch, nodeId: string): boolean {
  if (watch.kind === "none") return false;
  return watch.kind === "all" || watch.nodeIds.has(nodeId);
}

export function bandKeyOf(message: Pick<SpectrumRelayMessage, "nodeId" | "band" | "centerHz">): string {
  return `${message.nodeId}|${message.band ?? `@${Math.round(message.centerHz)}`}`;
}

type Held = { message: SpectrumRelayMessage; at: number };

export class SpectrumStream {
  private readonly last = new Map<string, Held>();

  admit(message: SpectrumRelayMessage, at: number): boolean {
    const key = bandKeyOf(message);
    const previous = this.last.get(key);
    if (previous && at - previous.at < MIN_FRAME_GAP_MS) return false;
    this.last.set(key, { message, at });
    return true;
  }

  latestFor(watch: SpectrumWatch, at: number): SpectrumRelayMessage[] {
    const frames: SpectrumRelayMessage[] = [];
    for (const [key, held] of this.last) {
      if (at - held.at > LAST_FRAME_MAX_AGE_MS) {
        this.last.delete(key);
        continue;
      }
      if (isWatching(watch, held.message.nodeId)) frames.push(held.message);
    }
    return frames;
  }

  clear(): void {
    this.last.clear();
  }
}
