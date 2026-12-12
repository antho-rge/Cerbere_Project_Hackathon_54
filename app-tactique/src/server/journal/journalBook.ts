import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { JournalEntry } from "../../shared/protocol.ts";
import { ObservationJournal } from "../observations/observationJournal.ts";
import { matchesJournalQuery, type JournalQuery } from "./journalQuery.ts";

export const JOURNAL_FOLDER = "journal";
export const JOURNAL_PREFIX = "journal";
export const MAX_JOURNAL_BYTES_PER_DAY = 50 * 1024 * 1024;
export const JOURNAL_MEMORY = 20_000;
export const TRANSIENT_KINDS: ReadonlySet<string> = new Set(["bearing", "iq-request"]);

export type JournalBookOptions = { directory?: string | null; maxBytesPerDay?: number; memory?: number };

export type JournalPage = { entries: JournalEntry[]; total: number };

export class JournalBook {
  readonly writer: ObservationJournal | null;
  private entries: JournalEntry[] = [];
  private readonly memory: number;
  private isFullReported = false;

  constructor(options: JournalBookOptions = {}) {
    this.memory = options.memory ?? JOURNAL_MEMORY;
    this.writer = options.directory
      ? new ObservationJournal(options.directory, {
          prefix: JOURNAL_PREFIX,
          maxBytesPerDay: options.maxBytesPerDay ?? MAX_JOURNAL_BYTES_PER_DAY,
          onFull: (day, maxBytes) => this.reportFull(day, maxBytes),
        })
      : null;
    this.entries = this.loadRecent();
  }

  get isFull(): boolean {
    return this.isFullReported;
  }

  append(entry: JournalEntry): void {
    if (TRANSIENT_KINDS.has(entry.kind)) return;
    this.entries.push(entry);
    if (this.entries.length > this.memory) this.entries.splice(0, this.entries.length - this.memory);
    this.writer?.append(entry, entry.t);
  }

  query(query: JournalQuery): JournalPage {
    const matching: JournalEntry[] = [];
    for (let index = this.entries.length - 1; index >= 0; index -= 1) {
      const entry = this.entries[index]!;
      if (matchesJournalQuery(entry, query)) matching.push(entry);
    }
    return { entries: matching.slice(0, query.limit), total: matching.length };
  }

  async flushed(): Promise<void> {
    await this.writer?.flushed();
  }

  private reportFull(day: string, maxBytes: number): void {
    if (this.isFullReported) return;
    this.isFullReported = true;
    this.entries.push({
      t: Date.now(),
      level: "warning",
      kind: "journal-full",
      text: `Journal du ${day} plein (${Math.round(maxBytes / 1024 / 1024)} Mo) : les entrées suivantes ne sont plus écrites sur le disque ce jour-là`,
      trackId: null,
      nodeId: null,
      droneId: null,
    });
  }

  private loadRecent(): JournalEntry[] {
    if (!this.writer) return [];
    const loaded: JournalEntry[] = [];
    for (const name of this.writer.dayFiles().reverse()) {
      const lines = readFileSync(join(this.writer.directory, name), "utf8").split("\n").filter(Boolean).reverse();
      for (const line of lines) {
        const entry = parseEntry(line);
        if (entry) loaded.push(entry);
        if (loaded.length >= this.memory) return loaded.reverse();
      }
    }
    return loaded.reverse();
  }
}

function parseEntry(line: string): JournalEntry | null {
  try {
    const value = JSON.parse(line) as Partial<JournalEntry>;
    if (typeof value.t !== "number" || typeof value.text !== "string" || typeof value.kind !== "string" || typeof value.level !== "string") return null;
    return {
      t: value.t,
      level: value.level,
      kind: value.kind,
      text: value.text,
      trackId: value.trackId ?? null,
      nodeId: value.nodeId ?? null,
      droneId: value.droneId ?? null,
    };
  } catch {
    return null;
  }
}
