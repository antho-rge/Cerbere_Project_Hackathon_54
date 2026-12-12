import { existsSync, readdirSync, statSync } from "node:fs";
import { appendFile, mkdir, rm } from "node:fs/promises";
import { join } from "node:path";
import type { JournalStatus } from "../../shared/observations.ts";

export const OBSERVATIONS_FOLDER = "observations";
export const MAX_JOURNAL_BYTES_PER_DAY = 200 * 1024 * 1024;
const DAY_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

export type JournalOptions = {
  maxBytesPerDay?: number;
  prefix?: string;
  onFull?: (day: string, maxBytes: number) => void;
  onError?: (error: Error) => void;
};

type Pending = { day: string; text: string };

export class ObservationJournal {
  readonly directory: string;
  private readonly maxBytesPerDay: number;
  private readonly onFull: (day: string, maxBytes: number) => void;
  private readonly onError: (error: Error) => void;
  private readonly bytesByDay = new Map<string, number>();
  private readonly fullDays = new Set<string>();
  private pending: Pending[] = [];
  private writing: Promise<void> | null = null;
  private hasFolder = false;
  private readonly prefix: string;
  private readonly filePattern: RegExp;

  constructor(directory: string, options: JournalOptions = {}) {
    this.directory = directory;
    this.maxBytesPerDay = options.maxBytesPerDay ?? MAX_JOURNAL_BYTES_PER_DAY;
    this.onFull = options.onFull ?? (() => undefined);
    this.onError = options.onError ?? (() => undefined);
    this.prefix = options.prefix ?? OBSERVATIONS_FOLDER;
    this.filePattern = new RegExp(`^${this.prefix}-(\\d{4}-\\d{2}-\\d{2})\\.jsonl$`);
  }

  fileNameOf(day: string): string {
    return `${this.prefix}-${day}.jsonl`;
  }

  dayFiles(): string[] {
    return this.files().sort();
  }

  append(record: object, at: number): boolean {
    const day = dayOf(at);
    if (this.fullDays.has(day)) return false;
    const text = `${JSON.stringify(record)}\n`;
    const size = Buffer.byteLength(text);
    const used = this.bytesOf(day);
    if (used + size > this.maxBytesPerDay) {
      this.fullDays.add(day);
      this.onFull(day, this.maxBytesPerDay);
      return false;
    }
    this.bytesByDay.set(day, used + size);
    this.pending.push({ day, text });
    this.writing ??= this.drain();
    return true;
  }

  async flushed(): Promise<void> {
    while (this.writing) await this.writing;
  }

  status(at: number): JournalStatus {
    const day = dayOf(at);
    return { day, file: this.fileNameOf(day), bytes: this.bytesOf(day), maxBytes: this.maxBytesPerDay, isFull: this.fullDays.has(day) };
  }

  pathOf(day: string): string | null {
    if (!DAY_PATTERN.test(day)) return null;
    const path = join(this.directory, this.fileNameOf(day));
    return existsSync(path) ? path : null;
  }

  async purge(): Promise<number> {
    this.pending = [];
    await this.flushed();
    const files = this.files();
    await Promise.all(files.map((name) => rm(join(this.directory, name), { force: true })));
    this.bytesByDay.clear();
    this.fullDays.clear();
    return files.length;
  }

  private files(): string[] {
    if (!existsSync(this.directory)) return [];
    return readdirSync(this.directory).filter((name) => this.filePattern.test(name));
  }

  private bytesOf(day: string): number {
    const known = this.bytesByDay.get(day);
    if (known !== undefined) return known;
    const path = join(this.directory, this.fileNameOf(day));
    const size = existsSync(path) ? statSync(path).size : 0;
    this.bytesByDay.set(day, size);
    return size;
  }

  private async drain(): Promise<void> {
    try {
      while (this.pending.length > 0) {
        const batch = this.pending;
        this.pending = [];
        if (!this.hasFolder) {
          await mkdir(this.directory, { recursive: true });
          this.hasFolder = true;
        }
        for (const [day, text] of groupByDay(batch)) await appendFile(join(this.directory, this.fileNameOf(day)), text);
      }
    } catch (error) {
      this.onError(error as Error);
    } finally {
      this.writing = null;
    }
  }
}

export function dayOf(t: number): string {
  const date = new Date(t);
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function fileNameOf(day: string): string {
  return `observations-${day}.jsonl`;
}

function groupByDay(batch: Pending[]): Map<string, string> {
  const grouped = new Map<string, string>();
  for (const item of batch) grouped.set(item.day, (grouped.get(item.day) ?? "") + item.text);
  return grouped;
}
