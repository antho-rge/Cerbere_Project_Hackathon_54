import type { EventEntry, EventLevel, JournalEntry } from "../shared/protocol.ts";

const CAPACITY = 300;
const BROADCAST_COUNT = 60;
export const GENERAL_KIND = "general";

export type EventTag = { kind?: string; trackId?: string | null; nodeId?: string | null; droneId?: string | null };

export type EventSink = (entry: JournalEntry) => void;

export class EventLog {
  private entries: EventEntry[] = [];
  private readonly now: () => number;
  private readonly sinks: EventSink[] = [];

  constructor(now: () => number) {
    this.now = now;
  }

  add(level: EventLevel, text: string, tag: EventTag = {}): void {
    const t = this.now();
    this.entries.push({ t, level, text });
    if (this.entries.length > CAPACITY) this.entries.splice(0, this.entries.length - CAPACITY);
    if (this.sinks.length === 0) return;
    const entry: JournalEntry = {
      t,
      level,
      kind: tag.kind ?? GENERAL_KIND,
      text,
      trackId: tag.trackId ?? null,
      nodeId: tag.nodeId ?? null,
      droneId: tag.droneId ?? null,
    };
    for (const sink of this.sinks) sink(entry);
  }

  subscribe(sink: EventSink): void {
    this.sinks.push(sink);
  }

  recent(): EventEntry[] {
    return this.entries.slice(-BROADCAST_COUNT);
  }

  clear(): void {
    this.entries = [];
  }
}
