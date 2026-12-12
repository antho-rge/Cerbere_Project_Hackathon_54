import type { EventLevel, JournalEntry } from "../../shared/protocol.ts";

export const DEFAULT_JOURNAL_LIMIT = 500;
export const MAX_JOURNAL_LIMIT = 5_000;
const LEVELS: readonly EventLevel[] = ["info", "detection", "alert", "warning"];

export type JournalQuery = { since: number | null; levels: EventLevel[]; kinds: string[]; words: string[]; limit: number };

export function journalQueryFrom(params: URLSearchParams): JournalQuery {
  return {
    since: timeOf(params.get("since")),
    levels: listOf(params.get("level")).filter((level): level is EventLevel => (LEVELS as readonly string[]).includes(level)),
    kinds: listOf(params.get("kind")),
    words: (params.get("q") ?? "").toLowerCase().split(/\s+/).filter(Boolean),
    limit: limitOf(params.get("limit")),
  };
}

export function matchesJournalQuery(entry: JournalEntry, query: JournalQuery): boolean {
  if (query.since !== null && entry.t < query.since) return false;
  if (query.levels.length > 0 && !query.levels.includes(entry.level)) return false;
  if (query.kinds.length > 0 && !query.kinds.includes(entry.kind)) return false;
  if (query.words.length === 0) return true;
  const haystack = [entry.text, entry.kind, entry.trackId, entry.nodeId, entry.droneId].filter(Boolean).join(" ").toLowerCase();
  return query.words.every((word) => haystack.includes(word));
}

function listOf(value: string | null): string[] {
  return (value ?? "")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function timeOf(value: string | null): number | null {
  if (!value) return null;
  const number = Number(value);
  if (Number.isFinite(number)) return number;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function limitOf(value: string | null): number {
  const number = Number(value);
  if (!value || !Number.isFinite(number) || number <= 0) return DEFAULT_JOURNAL_LIMIT;
  return Math.min(MAX_JOURNAL_LIMIT, Math.floor(number));
}
