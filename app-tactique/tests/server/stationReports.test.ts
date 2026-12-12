import { expect, test } from "bun:test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Recorder, ReplayRun, attachRecorder } from "../../src/server/recording.ts";
import type { DetectionMessage, TrackState } from "../../src/shared/protocol.ts";
import { HINT_MAX_LENGTH, reportFromDetection } from "../../src/server/stationReports.ts";
import { makeHarness, type Harness } from "./harness.ts";

const PC_TOIT = { lat: 48.81019, lon: 7.83826 };

function detection(harness: Harness, patch: Partial<DetectionMessage> = {}): DetectionMessage {
  return {
    type: "detection",
    nodeId: "n-pc-toit",
    t: harness.now(),
    freqHz: 5_799_846_102,
    bwHz: 10_000_000,
    rssiDb: -72.1,
    snrDb: 15.2,
    signature: "dji",
    confidence: 0.7,
    source: "sdr",
    external: true,
    hint: "vidéo DJI (forme du spectre) · ≈ 154 m ± 100 m",
    rangeM: 153.5,
    rangeSigmaM: 99.8,
    ...patch,
  };
}

function joinExternalStation(harness: Harness) {
  return harness.join(
    "n-pc-toit",
    { name: "PC toit", kind: "sdr", agentClass: "sdr-wide", caps: { sdr: "externe", iq: false, external: true, fMinHz: 70e6, fMaxHz: 6e9 } },
    PC_TOIT,
  );
}

function bandTracks(harness: Harness): TrackState[] {
  return harness.engine.state().tracks.filter((track) => track.trackId.startsWith("k-"));
}

test("relevé de poste : la détection qui ouvre la piste est publiée avec sa distance", () => {
  const harness = makeHarness();
  const station = joinExternalStation(harness);
  station.send(detection(harness));
  harness.advance(400);
  const track = bandTracks(harness)[0]!;
  expect(track.estimate).toBeNull();
  expect(track.reports).toHaveLength(1);
  const report = track.reports![0]!;
  expect(report).toMatchObject({ nodeId: "n-pc-toit", freqHz: 5_799_846_102, bwHz: 10_000_000, rssiDb: -72.1, snrDb: 15.2, signature: "dji", confidence: 0.7, rangeM: 153.5, rangeSigmaM: 99.8, isExternal: true });
  expect(report.hint).toContain("vidéo DJI");
  expect(report.ageMs).toBeGreaterThanOrEqual(400);
  expect(report.ageMs).toBeLessThan(500);
});

test("relevé de poste : le dernier relevé remplace le précédent, un par poste", () => {
  const harness = makeHarness();
  const station = joinExternalStation(harness);
  const other = harness.join("n-sdr-b", { name: "Bravo", kind: "sdr", agentClass: "sdr-wide", caps: { fMinHz: 70e6, fMaxHz: 6e9 } }, { lat: 48.811, lon: 7.839 });
  for (const rangeM of [250, 180, 120]) {
    station.send(detection(harness, { rangeM, t: harness.now() }));
    harness.advance(1000);
  }
  other.send(detection(harness, { nodeId: "n-sdr-b", external: undefined, hint: undefined, rangeM: undefined, rangeSigmaM: undefined, rssiDb: -80 }));
  harness.advance(200);
  const reports = bandTracks(harness)[0]!.reports!;
  expect(reports.map((report) => report.nodeId).sort()).toEqual(["n-pc-toit", "n-sdr-b"]);
  expect(reports.find((report) => report.nodeId === "n-pc-toit")!.rangeM).toBe(120);
  const plain = reports.find((report) => report.nodeId === "n-sdr-b")!;
  expect(plain).toMatchObject({ rangeM: null, rangeSigmaM: null, hint: null, isExternal: false });
});

test("relevé de poste : retiré au-delà de 12 s sans nouvelle", () => {
  const harness = makeHarness();
  const station = joinExternalStation(harness);
  station.send(detection(harness));
  harness.advance(11_000);
  expect(bandTracks(harness)[0]!.reports).toHaveLength(1);
  harness.advance(1_500);
  expect(bandTracks(harness)[0]!.reports).toHaveLength(0);
});

test("relevé de poste : valeurs reçues nettoyées", () => {
  const base = { type: "detection", nodeId: "a", t: 0, freqHz: 2.44e9, bwHz: 1e6, rssiDb: -70, snrDb: 12, signature: "unknown", confidence: 0.5 } as const;
  expect(reportFromDetection({ ...base, rangeM: -3, rangeSigmaM: 10 }, false)).toMatchObject({ rangeM: null, rangeSigmaM: null });
  expect(reportFromDetection({ ...base, rangeM: Number.NaN }, false).rangeM).toBeNull();
  expect(reportFromDetection({ ...base, rangeM: 0 }, false).rangeM).toBeNull();
  expect(reportFromDetection({ ...base, rangeM: 80, rangeSigmaM: -1 }, false)).toMatchObject({ rangeM: 80, rangeSigmaM: null });
  expect(reportFromDetection({ ...base, rangeM: 80, rangeSigmaM: 0 }, false)).toMatchObject({ rangeM: 80, rangeSigmaM: 0 });
  expect(reportFromDetection({ ...base, rangeM: "120" as unknown as number }, false).rangeM).toBeNull();
  expect(reportFromDetection({ ...base, hint: "x".repeat(400) }, false).hint).toHaveLength(HINT_MAX_LENGTH);
  expect(reportFromDetection({ ...base, hint: "   " }, false).hint).toBeNull();
  expect(reportFromDetection({ ...base, hint: 42 as unknown as string }, false).hint).toBeNull();
  expect(reportFromDetection(base, true).isExternal).toBe(true);
});

test("signature : une piste ouverte en inconnu prend la signature connue, sans jamais redescendre", () => {
  const harness = makeHarness();
  const station = joinExternalStation(harness);
  station.send(detection(harness, { signature: "unknown", confidence: 0.5 }));
  harness.advance(500);
  expect(bandTracks(harness)[0]!.signature).toBe("unknown");
  station.send(detection(harness, { t: harness.now() }));
  harness.advance(500);
  expect(bandTracks(harness)).toHaveLength(1);
  expect(bandTracks(harness)[0]!.signature).toBe("dji");
  station.send(detection(harness, { signature: "unknown", confidence: 0.5, t: harness.now() }));
  station.send(detection(harness, { t: harness.now() }));
  harness.advance(500);
  expect(bandTracks(harness)[0]!.signature).toBe("dji");
  const announcements = harness.engine.events.recent().filter((entry) => entry.text.includes("identifiée"));
  expect(announcements).toHaveLength(1);
  expect(announcements[0]!.text).toContain("k-1 identifiée : DJI");
});

test("poste en relais seul : la piste reste à confirmer tant qu'il signale, puis revient après une perte", () => {
  const harness = makeHarness();
  const station = joinExternalStation(harness);
  for (let second = 0; second < 20; second += 1) {
    station.send(detection(harness, { t: harness.now() }));
    harness.advance(1000);
  }
  expect(bandTracks(harness)[0]!.status).toBe("candidate");
  harness.advance(13_000);
  station.send({ type: "pose", nodeId: "n-pc-toit", t: harness.now(), lat: PC_TOIT.lat, lon: PC_TOIT.lon });
  harness.advance(500);
  expect(bandTracks(harness)[0]!.status).toBe("lost");
  station.send(detection(harness, { t: harness.now(), rangeM: 60 }));
  harness.advance(500);
  const revived = bandTracks(harness)[0]!;
  expect(revived.status).toBe("candidate");
  expect(revived.reports![0]!.rangeM).toBe(60);
  expect(revived.estimate).toBeNull();
});

test("rejeu de session : les relevés et la distance suivent", () => {
  const harness = makeHarness();
  const file = join(mkdtempSync(join(tmpdir(), "releves-")), "session.jsonl");
  const recorder = new Recorder(file, { startedAt: harness.now(), scenarioId: null, center: { lat: PC_TOIT.lat, lon: PC_TOIT.lon } });
  attachRecorder(harness.engine, recorder);
  const station = joinExternalStation(harness);
  for (const rangeM of [250, 200, 150, 90]) {
    station.send(detection(harness, { rangeM, t: harness.now() }));
    harness.advance(1000);
  }
  recorder.flush();
  const run = new ReplayRun(file, 1);
  let realNow = 0;
  while (!run.isFinished) {
    realNow += 40;
    run.step(realNow);
  }
  const report = run.engine.state().tracks.find((track) => track.trackId === "k-1")!.reports![0]!;
  expect(report).toMatchObject({ nodeId: "n-pc-toit", rangeM: 90, rangeSigmaM: 99.8, isExternal: true });
});

test("poste en relais : aucune tâche de mesure ne lui est envoyée et il reste en veille sur la carte", () => {
  const harness = makeHarness();
  const station = joinExternalStation(harness);
  for (let second = 0; second < 6; second += 1) {
    station.send(detection(harness, { t: harness.now() }));
    harness.advance(1000);
  }
  expect(station.received.filter((message) => message.type === "task")).toHaveLength(0);
  const node = harness.engine.state().nodes.find((candidate) => candidate.nodeId === "n-pc-toit")!;
  expect(node.taskCenterHz).toBeNull();
  expect(bandTracks(harness)[0]!.status).toBe("candidate");
});
