import type { EventEntry, EventLevel, JournalEntry } from "../../shared/protocol.ts";
import { withToken } from "./token.ts";

export type LevelFilter = EventLevel | "tous";

export type JournalFilter = { level: LevelFilter; kind: string; text: string };

export const EMPTY_JOURNAL_FILTER: JournalFilter = { level: "tous", kind: "tous", text: "" };

export const LEVEL_TEXT: Record<EventLevel, string> = { info: "info", detection: "détection", alert: "alerte", warning: "attention" };

export const LEVEL_FILTERS: readonly { value: LevelFilter; text: string }[] = [
  { value: "tous", text: "Tout" },
  { value: "alert", text: "Alertes" },
  { value: "detection", text: "Détections" },
  { value: "warning", text: "Attention" },
  { value: "info", text: "Infos" },
];

export const FALLBACK_KIND = "événement";

export function entriesFromEvents(events: readonly EventEntry[]): JournalEntry[] {
  return [...events].reverse().map((event) => ({ t: event.t, level: event.level, kind: FALLBACK_KIND, text: event.text, trackId: null, nodeId: null, droneId: null }));
}

export function filterEntries(entries: readonly JournalEntry[], filter: JournalFilter): JournalEntry[] {
  const needle = filter.text.trim().toLowerCase();
  return entries.filter(
    (entry) =>
      (filter.level === "tous" || entry.level === filter.level) &&
      (filter.kind === "tous" || entry.kind === filter.kind) &&
      (needle === "" || `${entry.text} ${entry.kind} ${entry.trackId ?? ""} ${entry.nodeId ?? ""} ${entry.droneId ?? ""}`.toLowerCase().includes(needle)),
  );
}

export function kindsOf(entries: readonly JournalEntry[]): string[] {
  return [...new Set(entries.map((entry) => entry.kind))].sort((a, b) => a.localeCompare(b, "fr"));
}

export function journalQuery(filter: JournalFilter, limit: number): string {
  const params = new URLSearchParams();
  if (filter.level !== "tous") params.set("level", filter.level);
  if (filter.kind !== "tous") params.set("kind", filter.kind);
  if (filter.text.trim()) params.set("q", filter.text.trim());
  params.set("limit", String(limit));
  return params.toString();
}

export function journalCsvUrl(filter: JournalFilter): string {
  const query = journalQuery(filter, 100_000);
  return withToken(`/api/journal.csv?${query}`);
}

export type JournalTarget = { kind: "piste"; id: string } | { kind: "drone"; id: string } | { kind: "poste"; id: string };

export function journalTarget(entry: JournalEntry): JournalTarget | null {
  if (entry.trackId) return { kind: "piste", id: entry.trackId };
  if (entry.droneId) return { kind: "drone", id: entry.droneId };
  if (entry.nodeId) return { kind: "poste", id: entry.nodeId };
  return null;
}

export const TARGET_TEXT: Record<JournalTarget["kind"], string> = { piste: "voir la piste", drone: "ouvrir la fiche", poste: "voir le poste" };

export function parseJournal(body: unknown): { entries: JournalEntry[]; total: number } {
  const raw = (body as { entries?: unknown; total?: unknown } | null) ?? {};
  const entries = Array.isArray(raw.entries)
    ? raw.entries
        .filter((item): item is Partial<JournalEntry> => typeof item === "object" && item !== null && typeof (item as JournalEntry).t === "number" && typeof (item as JournalEntry).text === "string")
        .map((item) => ({
          t: item.t!,
          level: item.level ?? "info",
          kind: item.kind || FALLBACK_KIND,
          text: item.text!,
          trackId: item.trackId ?? null,
          nodeId: item.nodeId ?? null,
          droneId: item.droneId ?? null,
        }))
    : [];
  return { entries, total: typeof raw.total === "number" ? raw.total : entries.length };
}

const KIND_LABELS: Record<string, string> = {
  "camera-enter": "Entrée dans le champ d'une caméra",
  "camera-leave": "Sortie du champ d'une caméra",
  "capture-received": "Extrait I/Q reçu",
  "drone-first-seen": "Nouveau drone",
  "drone-lost": "Drone perdu",
  "drone-merged": "Drones fusionnés",
  "drone-track-attached": "Piste rattachée",
  "iq-request": "Demande d'I/Q",
  "node-forgotten": "Poste oublié",
  "node-offline": "Poste hors ligne",
  "node-online": "Poste en ligne",
  "journal-full": "Journal plein",
  "remoteid-coherent": "Remote ID cohérent",
  "remoteid-linked": "Remote ID rapproché",
  "remoteid-new": "Remote ID nouveau",
  "remoteid-suspect": "Remote ID suspect",
  "remoteid-unlinked": "Remote ID détaché",
  "target-approaching": "Approche",
  "track-confirmed": "Piste confirmée",
  "track-forgotten": "Piste oubliée",
  "track-lost": "Piste perdue",
  "track-opened": "Piste ouverte",
  "track-revived": "Piste reprise",
  "signature-identified": "Signature identifiée",
  "family-identified": "Famille identifiée",
  "model-identified": "Modèle identifié",
  "remoteid-expired": "Remote ID expiré",
  purge: "Remise à zéro",
  general: "Général",
};

export function kindLabel(kind: string): string {
  const known = KIND_LABELS[kind];
  if (known) return known;
  const spaced = kind.replace(/[-_]/g, " ").trim();
  return spaced ? spaced.charAt(0).toUpperCase() + spaced.slice(1) : FALLBACK_KIND;
}
