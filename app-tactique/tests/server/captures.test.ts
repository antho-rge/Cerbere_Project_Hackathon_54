import { expect, test } from "bun:test";
import { existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { CaptureBook } from "../../src/server/iqCaptures/captureBook.ts";
import { CaptureFiles } from "../../src/server/iqCaptures/captureFiles.ts";
import { Engine } from "../../src/server/engine.ts";
import { EventLog } from "../../src/server/events.ts";
import { ReplayRun, type SessionLine } from "../../src/server/recording.ts";
import { bytesToBase64 } from "../../src/shared/codec.ts";
import type { CaptureMessage, ClientMessage, DetectionMessage } from "../../src/shared/protocol.ts";
import { START, makeHarness } from "./harness.ts";

function capture(t: number, patch: Partial<CaptureMessage> = {}): CaptureMessage {
  return {
    type: "capture",
    nodeId: "n-pc",
    t,
    captureId: "iq-1",
    centerHz: 5_800_000_000,
    rateHz: 20_000_000,
    format: "cs8",
    freqHz: 5_801_000_000,
    durationMs: 6,
    analysis: { t, family: "dji-ocusync", label: "OcuSync", confidence: 0.8 },
    dataB64: bytesToBase64(new Uint8Array(4096).fill(7)),
    ...patch,
  };
}

function detection(t: number, freqHz: number): DetectionMessage {
  return { type: "detection", nodeId: "n-pc", t, freqHz, bwHz: 1e7, rssiDb: -70, snrDb: 20, signature: "unknown", confidence: 0.6, source: "sdr" };
}

function harnessWithFiles() {
  const directory = mkdtempSync(join(tmpdir(), "captures-"));
  let clock = START;
  const engine = new Engine(() => clock, 1, { capturesDir: directory });
  const sent: unknown[] = [];
  const link = { linkId: "l", origin: "socket" as const, send: (message: unknown) => sent.push(message) };
  engine.receive(link, { type: "hello", nodeId: "n-pc", name: "PC toit", kind: "sdr", agentClass: "sdr-wide", caps: { sdr: "externe", external: true } });
  engine.receive(link, { type: "pose", nodeId: "n-pc", t: clock, lat: 48.7, lon: 6.2 });
  const advance = (ms: number) => {
    for (let elapsed = 0; elapsed < ms; elapsed += 40) {
      clock += 40;
      engine.step();
    }
  };
  return { engine, directory, send: (message: ClientMessage) => engine.receive(link, message), advance, now: () => clock };
}

test("un extrait I/Q est stocké en SigMF, rattaché à la piste la plus proche en fréquence, sans créer de piste", () => {
  const { engine, directory, send, advance, now } = harnessWithFiles();
  expect(send(capture(now()))).toBe(true);
  advance(1_100);
  expect(engine.state().tracks).toHaveLength(0);
  expect(engine.captures.list()[0]!.trackId).toBeNull();
  send(detection(now(), 5_760_000_000));
  send(detection(now(), 2_437_000_000));
  advance(1_100);
  send(capture(now(), { captureId: "iq-2" }));
  advance(1_100);
  const tracks = engine.state().tracks;
  const fiveGhz = tracks.find((track) => track.freqHz > 5e9)!;
  expect(tracks).toHaveLength(2);
  expect(fiveGhz.captureCount).toBe(1);
  expect(fiveGhz.signature).toBe("dji");
  expect(tracks.find((track) => track.freqHz < 3e9)!.captureCount).toBe(0);
  const ref = engine.captures.get("iq-2")!;
  expect(ref).toMatchObject({ trackId: fiveGhz.trackId, bytes: 4096, format: "cs8", freqHz: 5_801_000_000 });
  expect(readFileSync(join(directory, "iq-2.sigmf-data")).length).toBe(4096);
  const meta = JSON.parse(readFileSync(join(directory, "iq-2.sigmf-meta"), "utf8"));
  expect(meta.global["core:datatype"]).toBe("ci8");
  expect(meta.global["core:sample_rate"]).toBe(20_000_000);
  expect(meta.captures[0]["core:frequency"]).toBe(5_800_000_000);
  expect(meta.annotations[0]["core:label"]).toBe("OcuSync");
  expect(engine.journal.query({ since: null, levels: [], kinds: ["capture-received"], words: [], limit: 10 }).total).toBe(2);
  const reloaded = new CaptureBook(new EventLog(() => START), new CaptureFiles(directory));
  expect(reloaded.list().map((item) => item.captureId).sort()).toEqual(["iq-1", "iq-2"]);
});

test("plafond en nombre et en octets : les plus anciens sont oubliés, fichiers compris", () => {
  const directory = mkdtempSync(join(tmpdir(), "captures-plafond-"));
  const book = new CaptureBook(new EventLog(() => START), new CaptureFiles(directory), { maxCount: 3, maxBytes: 10_000 });
  for (let index = 0; index < 5; index += 1) book.add(capture(START + index, { captureId: `iq-${index}` }), { nodeId: "n-pc", name: "PC" }, [], START + index);
  expect(book.list().map((ref) => ref.captureId)).toEqual(["iq-4", "iq-3"]);
  expect(existsSync(join(directory, "iq-0.sigmf-data"))).toBe(false);
  expect(existsSync(join(directory, "iq-4.sigmf-meta"))).toBe(true);
  expect(book.remove("iq-4")).toBe(true);
  expect(book.remove("iq-4")).toBe(false);
  expect(existsSync(join(directory, "iq-4.sigmf-data"))).toBe(false);
});

test("enregistrement et rejeu d'une session avec un extrait I/Q : rien n'est écrit sur le disque", () => {
  const harness = makeHarness();
  const lines: SessionLine[] = [
    { kind: "header", version: 1, startedAt: START, scenarioId: null, center: { lat: 48.7, lon: 6.2 } },
    { kind: "msg", t: START + 10, linkId: "l1", origin: "socket", message: { type: "hello", nodeId: "n-pc", name: "PC", kind: "sdr" } },
    { kind: "msg", t: START + 20, linkId: "l1", origin: "socket", message: capture(START + 20) },
  ];
  const file = join(mkdtempSync(join(tmpdir(), "rejeu-capture-")), "session.jsonl");
  writeFileSync(file, lines.map((line) => JSON.stringify(line)).join("\n"));
  const run = new ReplayRun(file, 100);
  run.step(0);
  run.step(1_000);
  expect(run.engine.captures.list().map((ref) => ref.captureId)).toEqual(["iq-1"]);
  expect(run.engine.captures.dataPath("iq-1")).toBeNull();
  expect(harness.engine.captures.list()).toHaveLength(0);
});
