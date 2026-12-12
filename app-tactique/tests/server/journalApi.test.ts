import { afterAll, describe, expect, test } from "bun:test";
import { existsSync, mkdtempSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { startServer, type RunningServer } from "../../src/server/server.ts";
import { bytesToBase64 } from "../../src/shared/codec.ts";
import type { CaptureRef, ClientMessage, JournalEntry, ServerMessage, TrackSample } from "../../src/shared/protocol.ts";

const TOKEN = "journal-54";
const started: RunningServer[] = [];

afterAll(async () => {
  for (const running of started) await running.stop();
});

describe("API du journal, des extraits I/Q et de l'historique", async () => {
  const sessionsDir = mkdtempSync(join(tmpdir(), "journal-api-"));
  const running = await startServer({ port: 0, hostname: "127.0.0.1", token: TOKEN, sessionsDir, cataloguePath: join(tmpdir(), "absent.json") });
  started.push(running);
  const base = `http://127.0.0.1:${running.server.port}`;
  const api = (path: string, init: RequestInit = {}) => fetch(`${base}${path}`, { ...init, headers: { "x-jeton": TOKEN } });
  const socket = new WebSocket(`ws://127.0.0.1:${running.server.port}/ws`);
  const errors: string[] = [];
  socket.onmessage = (event) => {
    const message = JSON.parse(String(event.data)) as ServerMessage;
    if (message.type === "error") errors.push(message.reason);
  };
  await new Promise((resolve) => (socket.onopen = resolve));
  const send = (message: ClientMessage) => socket.send(JSON.stringify(message));
  send({ type: "hello", nodeId: "n-pc", name: "PC toit", kind: "sdr", agentClass: "sdr-wide", caps: { sdr: "externe", external: true }, token: TOKEN });
  send({ type: "pose", nodeId: "n-pc", t: Date.now(), lat: 48.7152, lon: 6.2046, accM: 3 });
  send({ type: "detection", nodeId: "n-pc", t: Date.now(), freqHz: 5.8e9, bwHz: 1e7, rssiDb: -71, snrDb: 16, signature: "dji", confidence: 0.7, rangeM: 240, rangeSigmaM: 80, rangeSource: "passive" });
  await Bun.sleep(100);
  send({
    type: "capture",
    nodeId: "n-pc",
    t: Date.now(),
    captureId: "iq-api-1",
    centerHz: 5.8e9,
    rateHz: 2e7,
    format: "cs8",
    freqHz: 5.8e9,
    dataB64: bytesToBase64(new Uint8Array(1024).fill(3)),
  });
  send({ type: "capture", nodeId: "n-pc", t: Date.now(), captureId: "../x", centerHz: 5.8e9, rateHz: 2e7, format: "cs8", dataB64: "AAAA" } as ClientMessage);
  await Bun.sleep(1_300);
  socket.close();

  test("un extrait mal formé est refusé avec une raison, le reste passe", () => {
    expect(errors).toEqual(["capture.captureId"]);
  });

  test("routes refusées sans jeton", async () => {
    for (const path of ["/api/journal", "/api/journal.csv", "/api/captures", "/api/captures/iq-api-1/data", "/api/tracks/k-1/history"]) {
      expect((await fetch(`${base}${path}`)).status).toBe(401);
    }
    expect((await fetch(`${base}/api/captures/iq-api-1`, { method: "DELETE" })).status).toBe(401);
  });

  test("journal : entrées structurées, filtres, CSV", async () => {
    const all = (await (await api("/api/journal")).json()) as { entries: JournalEntry[]; total: number };
    const kinds = all.entries.map((entry) => entry.kind);
    expect(kinds).toContain("node-online");
    expect(kinds).toContain("track-opened");
    expect(kinds).toContain("capture-received");
    expect(all.entries[0]!.t).toBeGreaterThanOrEqual(all.entries.at(-1)!.t);
    const opened = (await (await api("/api/journal?kind=track-opened&q=pc%20toit")).json()) as { entries: JournalEntry[]; total: number };
    expect(opened.total).toBe(1);
    expect(opened.entries[0]).toMatchObject({ trackId: "k-1", nodeId: "n-pc", level: "detection" });
    const csv = await (await api("/api/journal.csv?kind=capture-received")).text();
    expect(csv.split("\r\n")[1]).toContain(";capture-received;k-1;n-pc;;");
    const files = readdirSync(join(sessionsDir, "journal"));
    expect(files.some((name) => /^journal-\d{4}-\d{2}-\d{2}\.jsonl$/.test(name))).toBe(true);
  });

  test("extraits I/Q : liste, données, description, effacement", async () => {
    const listed = (await (await api("/api/captures?trackId=k-1")).json()) as { captures: CaptureRef[] };
    expect(listed.captures.map((ref) => ref.captureId)).toEqual(["iq-api-1"]);
    const data = await api("/api/captures/iq-api-1/data");
    expect(new Uint8Array(await data.arrayBuffer()).length).toBe(1024);
    const meta = (await (await api("/api/captures/iq-api-1/meta")).json()) as { global: Record<string, unknown> };
    expect(meta.global["core:datatype"]).toBe("ci8");
    expect((await api("/api/captures/inconnu/meta")).status).toBe(404);
    expect((await api("/api/captures/iq-api-1", { method: "DELETE" })).status).toBe(200);
    expect(existsSync(join(sessionsDir, "captures", "iq-api-1.sigmf-data"))).toBe(false);
    expect((await api("/api/captures/iq-api-1", { method: "DELETE" })).status).toBe(404);
  });

  test("historique d'une piste : niveaux et distance du poste", async () => {
    const history = (await (await api("/api/tracks/k-1/history")).json()) as { samples: TrackSample[] };
    expect(history.samples.find((sample) => sample.nodeId === "n-pc")).toMatchObject({ rssiDb: -71, snrDb: 16, rangeM: 240, lat: null });
    expect((await api("/api/tracks/k-99/history")).status).toBe(404);
  });
});
