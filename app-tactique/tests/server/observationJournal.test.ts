import { expect, test } from "bun:test";
import { existsSync, mkdtempSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { EventLog } from "../../src/server/events.ts";
import { ObservationBook } from "../../src/server/observations/observationBook.ts";
import { ObservationJournal, dayOf } from "../../src/server/observations/observationJournal.ts";
import type { SightingsMessage } from "../../src/shared/protocol.ts";

const AT = new Date(2026, 11, 12, 17, 30).getTime();

function folder(): string {
  return join(mkdtempSync(join(tmpdir(), "ecoute-")), "observations");
}

test("une ligne JSON par message, dans le fichier du jour, dossier créé au besoin", async () => {
  const directory = folder();
  const journal = new ObservationJournal(directory);
  expect(journal.append({ a: 1 }, AT)).toBe(true);
  expect(journal.append({ a: 2 }, AT + 1)).toBe(true);
  expect(journal.append({ a: 3 }, AT + 24 * 3600 * 1000)).toBe(true);
  await journal.flushed();
  expect(dayOf(AT)).toBe("2026-12-12");
  const lines = readFileSync(join(directory, "observations-2026-12-12.jsonl"), "utf8").trim().split("\n");
  expect(lines.map((line) => JSON.parse(line))).toEqual([{ a: 1 }, { a: 2 }]);
  expect(existsSync(join(directory, "observations-2026-12-13.jsonl"))).toBe(true);
  expect(journal.status(AT)).toMatchObject({ day: "2026-12-12", bytes: 16, isFull: false });
});

test("plafond par jour : on cesse d'écrire et on le signale une seule fois", async () => {
  const directory = folder();
  const fulls: string[] = [];
  const journal = new ObservationJournal(directory, { maxBytesPerDay: 40, onFull: (day) => fulls.push(day) });
  expect(journal.append({ texte: "0123456789" }, AT)).toBe(true);
  expect(journal.append({ texte: "0123456789" }, AT)).toBe(false);
  expect(journal.append({ texte: "x" }, AT)).toBe(false);
  await journal.flushed();
  expect(fulls).toEqual(["2026-12-12"]);
  expect(readFileSync(join(directory, "observations-2026-12-12.jsonl"), "utf8")).toBe('{"texte":"0123456789"}\n');
  expect(journal.status(AT).isFull).toBe(true);
});

test("la taille d'un fichier déjà présent compte après un redémarrage", async () => {
  const directory = folder();
  const first = new ObservationJournal(directory);
  first.append({ texte: "0123456789" }, AT);
  await first.flushed();
  const second = new ObservationJournal(directory, { maxBytesPerDay: 30 });
  expect(second.append({ texte: "0123456789" }, AT)).toBe(false);
});

test("purge : fichiers du journal effacés, autres fichiers gardés", async () => {
  const directory = folder();
  const journal = new ObservationJournal(directory);
  journal.append({ a: 1 }, AT);
  journal.append({ a: 1 }, AT + 86_400_000);
  await journal.flushed();
  writeFileSync(join(directory, "notes.txt"), "à garder");
  expect(await journal.purge()).toBe(2);
  expect(readdirSync(directory)).toEqual(["notes.txt"]);
  expect(journal.status(AT).bytes).toBe(0);
  expect(journal.pathOf("2026-12-12")).toBeNull();
  expect(journal.pathOf("../../etc/passwd")).toBeNull();
});

test("le livre d'écoute écrit l'heure de réception, le nœud et sa position, et annonce la purge", async () => {
  const directory = folder();
  const events = new EventLog(() => AT);
  const book = new ObservationBook(events, () => AT, { directory });
  const message: SightingsMessage = { type: "sightings", nodeId: "p-1", t: AT - 300, wifi: [{ mac: "aa:bb:cc:00:00:01", ssid: "Box", freqHz: 2412e6, rssiDb: -50 }], ble: [] };
  book.record(message, { nodeId: "p-1", name: "Alpha", pose: { type: "pose", nodeId: "p-1", t: AT, lat: 48.7, lon: 6.2, accM: 4, headingDeg: 12 } });
  await book.journal!.flushed();
  const line = JSON.parse(readFileSync(join(directory, "observations-2026-12-12.jsonl"), "utf8"));
  expect(line).toEqual({ receivedT: AT, nodeId: "p-1", nodeName: "Alpha", observer: { lat: 48.7, lon: 6.2, accM: 4 }, t: AT - 300, wifi: message.wifi, ble: [] });
  expect(book.summary()).toMatchObject({ wifi: 1, ble: 0, drones: 0, total: 1 });
  expect(await book.purge()).toEqual({ emitters: 1, files: 1 });
  expect(book.summary().total).toBe(0);
  expect(events.recent().at(-1)!.text).toContain("Journal d'écoute purgé : 1 émetteur oublié, 1 fichier effacé");
});

test("journal plein annoncé dans le journal d'événements", () => {
  const events = new EventLog(() => AT);
  const book = new ObservationBook(events, () => AT, { directory: folder(), maxBytesPerDay: 10 });
  const message: SightingsMessage = { type: "sightings", nodeId: "p-1", t: AT, wifi: [], ble: [] };
  book.record(message, { nodeId: "p-1", name: "Alpha", pose: null });
  book.record(message, { nodeId: "p-1", name: "Alpha", pose: null });
  expect(events.recent().filter((entry) => entry.text.includes("plein"))).toHaveLength(1);
  expect(events.recent()[0]!.level).toBe("warning");
});
