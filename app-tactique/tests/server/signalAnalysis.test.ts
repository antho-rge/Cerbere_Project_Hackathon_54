import { expect, test } from "bun:test";
import type { DetectionMessage, SignalAnalysis, TrackState } from "../../src/shared/protocol.ts";
import { makeHarness, type Harness } from "./harness.ts";

const STATION = { lat: 48.81019, lon: 7.83826 };

function analysis(patch: Partial<SignalAnalysis> = {}): SignalAnalysis {
  return { t: 1, family: "dji-ocusync", label: "OFDM 15 kHz : OcuSync", confidence: 0.7, evidence: ["plateau de 18 MHz"], ...patch };
}

function detection(harness: Harness, patch: Partial<DetectionMessage> = {}): DetectionMessage {
  return {
    type: "detection",
    nodeId: "n-pc",
    t: harness.now(),
    freqHz: 5_800_000_000,
    bwHz: 18_000_000,
    rssiDb: -70,
    snrDb: 18,
    signature: "unknown",
    confidence: 0.5,
    source: "sdr",
    ...patch,
  };
}

function setup() {
  const harness = makeHarness();
  const station = harness.join("n-pc", { name: "PC toit", kind: "sdr", agentClass: "sdr-wide", caps: { sdr: "externe", iq: false, external: true, fMinHz: 70e6, fMaxHz: 6e9 } }, STATION);
  return { harness, station };
}

function bandTrack(harness: Harness): TrackState {
  return harness.engine.state().tracks.find((track) => track.trackId.startsWith("k-"))!;
}

test("une famille reconnue fait monter une piste unknown, une fois, avec une entrée de journal", () => {
  const { harness, station } = setup();
  station.send(detection(harness));
  harness.advance(300);
  expect(bandTrack(harness).signature).toBe("unknown");
  station.send(detection(harness, { analysis: analysis(), radialSpeedMs: -3.5, rangeM: 180, rangeSigmaM: 60, rangeSource: "radar" }));
  station.send(detection(harness, { analysis: analysis({ family: "fhss-chirp", label: "chirps", confidence: 0.9 }) }));
  harness.advance(300);
  const track = bandTrack(harness);
  expect(track.signature).toBe("dji");
  expect(track.analysis!.family).toBe("fhss-chirp");
  expect(track.lastSeenT).toBeGreaterThan(0);
  const identified = harness.engine.journal.query({ since: null, levels: [], kinds: ["family-identified"], words: [], limit: 50 });
  expect(identified.entries.filter((entry) => entry.text.includes("identifiée par l'analyse"))).toHaveLength(1);
  expect(identified.entries.every((entry) => entry.trackId === track.trackId && entry.nodeId === "n-pc")).toBe(true);
});

test("relevé de poste : analyse, vitesse radiale et origine de la distance", () => {
  const { harness, station } = setup();
  station.send(detection(harness, { signature: "dji", analysis: analysis(), radialSpeedMs: -3.5, rangeM: 180, rangeSigmaM: 60, rangeSource: "radar" }));
  harness.advance(300);
  const report = bandTrack(harness).reports![0]!;
  expect(report.analysis!.family).toBe("dji-ocusync");
  expect(report.radialSpeedMs).toBe(-3.5);
  expect(report.rangeSource).toBe("radar");
  station.send(detection(harness, { signature: "dji", rangeSource: "radar" }));
  harness.advance(100);
  expect(bandTrack(harness).reports![0]!).toMatchObject({ rangeM: null, rangeSource: null, radialSpeedMs: null, analysis: null });
});

test("une analyse moins sûre ne remplace pas la plus sûre récente", () => {
  const { harness, station } = setup();
  station.send(detection(harness, { signature: "dji", analysis: analysis({ confidence: 0.9, t: harness.now() }) }));
  station.send(detection(harness, { signature: "dji", analysis: analysis({ confidence: 0.3, t: harness.now() + 1000, label: "douteuse" }) }));
  harness.advance(300);
  expect(bandTrack(harness).analysis!.confidence).toBe(0.9);
});
