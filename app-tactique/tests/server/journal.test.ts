import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { EventLog } from "../../src/server/events.ts";
import { JournalBook } from "../../src/server/journal/journalBook.ts";
import { journalCsv } from "../../src/server/journal/journalCsv.ts";
import { journalQueryFrom } from "../../src/server/journal/journalQuery.ts";

const T0 = Date.UTC(2026, 11, 12, 17, 0, 0);

function bookWithEvents(directory: string | null) {
  let clock = T0;
  const events = new EventLog(() => clock);
  const journal = new JournalBook({ directory });
  events.subscribe((entry) => journal.append(entry));
  const at = (t: number) => {
    clock = t;
  };
  return { events, journal, at };
}

test("le journal garde des entrées structurées, sans les relèvements, et events reste inchangé", () => {
  const { events, journal, at } = bookWithEvents(null);
  events.add("detection", "Piste k-1 ouverte", { kind: "track-opened", trackId: "k-1", nodeId: "n-1" });
  at(T0 + 1_000);
  events.add("info", "Relèvement Alpha : 120°", { kind: "bearing", nodeId: "n-1" });
  at(T0 + 2_000);
  events.add("info", "Ordre o-1 envoyé");
  expect(events.recent()).toHaveLength(3);
  expect(Object.keys(events.recent()[0]!)).toEqual(["t", "level", "text"]);
  const page = journal.query(journalQueryFrom(new URLSearchParams()));
  expect(page.total).toBe(2);
  expect(page.entries[0]).toEqual({ t: T0 + 2_000, level: "info", kind: "general", text: "Ordre o-1 envoyé", trackId: null, nodeId: null, droneId: null });
  expect(page.entries[1]).toMatchObject({ kind: "track-opened", trackId: "k-1", nodeId: "n-1" });
});

test("filtres since, level, kind, q et limit", () => {
  const { events, journal, at } = bookWithEvents(null);
  for (let index = 0; index < 10; index += 1) {
    at(T0 + index * 1_000);
    events.add(index % 2 === 0 ? "alert" : "info", `Piste k-${index} ${index === 7 ? "DJI Mavic" : "inconnue"}`, { kind: index < 5 ? "track-opened" : "track-lost", trackId: `k-${index}` });
  }
  const query = (text: string) => journal.query(journalQueryFrom(new URLSearchParams(text)));
  expect(query("since=" + (T0 + 8_000)).total).toBe(2);
  expect(query("level=alert").total).toBe(5);
  expect(query("kind=track-lost,track-opened&level=info").total).toBe(5);
  expect(query("q=dji mavic").entries.map((entry) => entry.trackId)).toEqual(["k-7"]);
  expect(query("q=K-7").total).toBe(1);
  const limited = query("limit=3");
  expect(limited.total).toBe(10);
  expect(limited.entries.map((entry) => entry.trackId)).toEqual(["k-9", "k-8", "k-7"]);
  expect(query(`since=${new Date(T0 + 9_000).toISOString()}`).total).toBe(1);
});

test("journal sur disque : un fichier par jour, relu au démarrage", async () => {
  const directory = mkdtempSync(join(tmpdir(), "journal-"));
  const { events, journal } = bookWithEvents(directory);
  events.add("warning", "Piste k-1 perdue", { kind: "track-lost", trackId: "k-1" });
  events.add("info", "Relèvement", { kind: "bearing" });
  await journal.flushed();
  const files = readdirSync(directory);
  expect(files).toHaveLength(1);
  expect(files[0]).toMatch(/^journal-\d{4}-\d{2}-\d{2}\.jsonl$/);
  const lines = readFileSync(join(directory, files[0]!), "utf8").trim().split("\n");
  expect(lines).toHaveLength(1);
  expect(JSON.parse(lines[0]!)).toMatchObject({ kind: "track-lost", trackId: "k-1", level: "warning" });
  const reopened = new JournalBook({ directory });
  expect(reopened.query(journalQueryFrom(new URLSearchParams())).entries[0]!.text).toBe("Piste k-1 perdue");
});

test("journal sur disque plafonné : au-delà, plus rien n'est écrit ce jour-là", async () => {
  const directory = mkdtempSync(join(tmpdir(), "journal-plein-"));
  const journal = new JournalBook({ directory, maxBytesPerDay: 400 });
  for (let index = 0; index < 20; index += 1) journal.append({ t: T0, level: "info", kind: "general", text: `entrée ${index}`, trackId: null, nodeId: null, droneId: null });
  await journal.flushed();
  const size = readFileSync(join(directory, readdirSync(directory)[0]!)).length;
  expect(size).toBeLessThanOrEqual(400);
  expect(journal.isFull).toBe(true);
  expect(journal.query(journalQueryFrom(new URLSearchParams())).total).toBe(21);
  expect(journal.query(journalQueryFrom(new URLSearchParams("kind=journal-full"))).total).toBe(1);
});

test("CSV : point-virgule, BOM, formules neutralisées", () => {
  const csv = journalCsv([
    { t: T0, level: "alert", kind: "track-confirmed", text: "=HYPERLINK(\"x\"); piste", trackId: "k-1", nodeId: "-n", droneId: null },
  ]);
  expect(csv.charCodeAt(0)).toBe(0xfeff);
  const lines = csv.slice(1).trim().split("\r\n");
  expect(lines[0]).toBe("horodatage;t_ms;niveau;type;piste;poste;drone;texte");
  expect(lines[1]).toContain(`;'-n;;"'=HYPERLINK(""x""); piste"`);
});
