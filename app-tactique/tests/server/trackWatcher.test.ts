import { expect, test } from "bun:test";
import { EventLog } from "../../src/server/events.ts";
import { JournalBook } from "../../src/server/journal/journalBook.ts";
import { journalQueryFrom } from "../../src/server/journal/journalQuery.ts";
import { TrackHistoryBook, FUSION_SAMPLE_NODE, HISTORY_KEEP_AFTER_LOSS_MS } from "../../src/server/tracking/trackHistory.ts";
import { TrackWatcher, type StationLookup } from "../../src/server/tracking/trackWatcher.ts";
import type { StationReport, TrackState } from "../../src/shared/protocol.ts";

const STATIONS: StationLookup = { name: (nodeId) => `poste ${nodeId}`, position: () => null, all: () => [] };

function report(rangeM: number | null, radialSpeedMs: number | null = null): StationReport {
  return { nodeId: "n-1", freqHz: 5.8e9, bwHz: 1e7, rssiDb: -70, snrDb: 15, signature: "dji", confidence: 0.7, hint: null, rangeM, rangeSigmaM: null, isExternal: true, ageMs: 0, radialSpeedMs };
}

function track(reports: StationReport[], patch: Partial<TrackState> = {}): TrackState {
  return { trackId: "k-1", freqHz: 5.8e9, signature: "dji", confirmedBy: [], estimate: null, heatmap: null, status: "confirmed", reports, ...patch };
}

function setup() {
  const events = new EventLog(() => 1_000);
  const journal = new JournalBook();
  events.subscribe((entry) => journal.append(entry));
  const watcher = new TrackWatcher(events);
  const kinds = (kind: string) => journal.query(journalQueryFrom(new URLSearchParams(`kind=${kind}`))).entries;
  return { watcher, kinds };
}

test("cible qui s'approche : une entrée par seuil franchi, réarmée seulement après éloignement net", () => {
  const { watcher, kinds } = setup();
  for (const rangeM of [800, 480, 470, 460, 240, 90, 95, 110, 120, 140, 90]) watcher.observe([track([report(rangeM)])], STATIONS);
  const texts = kinds("target-approaching").map((entry) => entry.text).reverse();
  expect(texts).toEqual(["Piste k-1 à 480 m de poste n-1 (sous 500 m)", "Piste k-1 à 240 m de poste n-1 (sous 250 m)", "Piste k-1 à 90 m de poste n-1 (sous 100 m)", "Piste k-1 à 90 m de poste n-1 (sous 100 m)"]);
  expect(kinds("target-approaching")[0]!.level).toBe("alert");
});

test("la première distance connue ne donne pas d'entrée : seul un franchissement en donne", () => {
  const { watcher, kinds } = setup();
  for (const rangeM of [90, 95, 80]) watcher.observe([track([report(rangeM)])], STATIONS);
  expect(kinds("target-approaching")).toHaveLength(0);
});

test("vitesse radiale d'approche : une entrée par épisode", () => {
  const { watcher, kinds } = setup();
  for (const speed of [-1, -4, -5, -6, 1, -3]) watcher.observe([track([report(null, speed)])], STATIONS);
  expect(kinds("target-approaching").map((entry) => entry.text).reverse()).toEqual(["Piste k-1 se rapproche de poste n-1 à 4 m/s", "Piste k-1 se rapproche de poste n-1 à 3 m/s"]);
});

test("modèle identifié : une entrée par changement d'identité", () => {
  const { watcher, kinds } = setup();
  watcher.observe([track([], { vendor: null, model: null })], STATIONS);
  watcher.observe([track([], { vendor: "DJI", model: null })], STATIONS);
  watcher.observe([track([], { vendor: "DJI", model: null })], STATIONS);
  watcher.observe([track([], { vendor: "DJI", model: "M3T", positionSource: "annoncée", announcedUasId: "1581F" })], STATIONS);
  expect(kinds("model-identified").map((entry) => entry.text).reverse()).toEqual(["Piste k-1 : modèle identifié DJI", "Piste k-1 : modèle identifié DJI M3T (par le Remote ID 1581F)"]);
});

test("historique par piste : niveaux dédoublonnés, positions, gardé un temps après la perte", () => {
  const book = new TrackHistoryBook();
  const located = track([], { estimate: { lat: 48.7, lon: 6.2, cep50M: 40, cep90M: 80 }, errorM: 12 });
  book.record(1_000, located, [{ nodeId: "n-1", at: 900, rssiDb: -70, snrDb: 15, rangeM: 300 }]);
  book.record(2_000, located, [{ nodeId: "n-1", at: 900, rssiDb: -70, snrDb: 15, rangeM: 300 }, { nodeId: "n-2", at: 1_900, rssiDb: -75, snrDb: null, rangeM: null }]);
  const samples = book.samples("k-1")!;
  expect(samples.filter((sample) => sample.nodeId === "n-1")).toHaveLength(1);
  expect(samples.filter((sample) => sample.nodeId === FUSION_SAMPLE_NODE)).toEqual([
    { t: 1_000, nodeId: FUSION_SAMPLE_NODE, rssiDb: null, snrDb: null, rangeM: null, lat: 48.7, lon: 6.2, errorM: 12 },
    { t: 2_000, nodeId: FUSION_SAMPLE_NODE, rssiDb: null, snrDb: null, rangeM: null, lat: 48.7, lon: 6.2, errorM: 12 },
  ]);
  book.prune(3_000, new Set());
  expect(book.samples("k-1")).not.toBeNull();
  book.prune(2_000 + HISTORY_KEEP_AFTER_LOSS_MS + 1, new Set());
  expect(book.samples("k-1")).toBeNull();
});
