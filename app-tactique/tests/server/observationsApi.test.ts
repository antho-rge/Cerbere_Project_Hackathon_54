import { afterAll, describe, expect, test } from "bun:test";
import { existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { ReplayRun, parseSession, type SessionLine } from "../../src/server/recording.ts";
import { startServer, type RunningServer } from "../../src/server/server.ts";
import type { ObservationsResponse } from "../../src/shared/observations.ts";
import type { ClientMessage, ServerMessage, SightingsMessage } from "../../src/shared/protocol.ts";
import { makeHarness } from "./harness.ts";

const TOKEN = "ecoute-54";
const started: RunningServer[] = [];

afterAll(async () => {
  for (const running of started) await running.stop();
});

function sightings(nodeId: string, t: number): SightingsMessage {
  return {
    type: "sightings",
    nodeId,
    t,
    wifi: [
      { mac: "d8:3a:dd:e2:4f:1b", ssid: "drone-pi-sensors", freqHz: 2437e6, bwHz: 20e6, rssiDb: -61, security: "WPA2", isDrone: true },
      { mac: "60:60:1f:00:00:01", ssid: "=HYPERLINK(\"x\")", freqHz: 5180e6, rssiDb: -70, security: "WPA3" },
      { mac: "8e:bf:ea:8f:90:98", ssid: null, freqHz: 5180e6, bwHz: 80e6, rssiDb: -78, security: "WPA3" },
    ],
    ble: [{ mac: "4a:11:22:33:44:55", name: "Montre; bureau", rssiDb: -70, count: 12, serviceUuids: ["fffa"], manufacturerIds: [2250], isRemoteId: false }],
  };
}

describe("moteur", () => {
  test("sightings accepté d'un nœud connu, sans piste ni fiche de drone, compteur dans l'état", () => {
    const harness = makeHarness();
    expect(harness.engine.receive({ linkId: "inconnu", origin: "socket", send: () => undefined }, sightings("p-x", harness.now()))).toBe(false);
    const phone = harness.join("phone-wifi", { name: "Wi-Fi", kind: "phone", agentClass: "phone-wifi" }, { lat: 48.71, lon: 6.2 });
    expect(phone.send(sightings("phone-wifi", harness.now()))).toBe(true);
    harness.advance(3_000);
    const state = harness.engine.state();
    expect(state.tracks).toHaveLength(0);
    expect(state.drones ?? []).toHaveLength(0);
    expect(state.heard).toEqual({ wifi: 3, ble: 1, drones: 2 });
    expect(JSON.stringify(state)).not.toContain("8e:bf:ea:8f:90:98");
    expect(harness.engine.observations.index.get("wifi", "d8:3a:dd:e2:4f:1b")!.bestAt).toMatchObject({ nodeId: "phone-wifi", lat: 48.71, lon: 6.2, accM: 4 });
  });

  test("enregistrement et rejeu d'une session contenant sightings", () => {
    const at = 1_797_090_000_000;
    const lines: SessionLine[] = [
      { kind: "header", version: 1, startedAt: at, scenarioId: null, center: { lat: 48.7, lon: 6.2 } },
      { kind: "msg", t: at + 10, linkId: "l1", origin: "socket", message: { type: "hello", nodeId: "phone-wifi", name: "Wi-Fi", kind: "phone" } as ClientMessage },
      { kind: "msg", t: at + 20, linkId: "l1", origin: "socket", message: sightings("phone-wifi", at + 20) },
    ];
    const file = join(mkdtempSync(join(tmpdir(), "rejeu-")), "session.jsonl");
    writeFileSync(file, lines.map((line) => JSON.stringify(line)).join("\n"));
    expect(parseSession(readFileSync(file, "utf8"))).toHaveLength(3);
    const run = new ReplayRun(file, 100);
    run.step(0);
    run.step(1_000);
    expect(run.isFinished).toBe(true);
    expect(run.engine.state().heard).toMatchObject({ wifi: 3, ble: 1 });
  });
});

describe("API d'écoute", async () => {
  const sessionsDir = mkdtempSync(join(tmpdir(), "ecoute-api-"));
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
  send({ type: "hello", nodeId: "phone-wifi", name: "Téléphone Wi-Fi", kind: "phone", agentClass: "phone-wifi", token: TOKEN });
  send({ type: "pose", nodeId: "phone-wifi", t: Date.now(), lat: 48.7152, lon: 6.2046, accM: 6 });
  send(sightings("phone-wifi", Date.now()));
  await Bun.sleep(200);
  socket.close();

  test("aucune erreur renvoyée au téléphone", () => {
    expect(errors).toEqual([]);
  });

  test("refus sans jeton sur chaque route", async () => {
    for (const path of ["/api/observations", "/api/observations.csv", "/api/observations/journal"]) expect((await fetch(`${base}${path}`)).status).toBe(401);
    expect((await fetch(`${base}/api/observations`, { method: "DELETE" })).status).toBe(401);
    expect(running.hub.live.observations.index.size).toBe(4);
  });

  test("résumé et filtres", async () => {
    const all = (await (await api("/api/observations")).json()) as ObservationsResponse;
    expect(all.summary).toMatchObject({ wifi: 3, ble: 1, drones: 2, total: 4 });
    expect(all.summary.journal.bytes).toBeGreaterThan(100);
    const drones = (await (await api("/api/observations?drones=1")).json()) as ObservationsResponse;
    expect(drones.emitters.map((item) => item.mac).sort()).toEqual(["60:60:1f:00:00:01", "d8:3a:dd:e2:4f:1b"]);
    expect(drones.emitters.find((item) => item.mac === "60:60:1f:00:00:01")!.vendor).toBe("DJI");
    const ble = (await (await api("/api/observations?type=ble")).json()) as ObservationsResponse;
    expect(ble.emitters.map((item) => item.name)).toEqual(["Montre; bureau"]);
    const searched = (await (await api("/api/observations?q=pi-sensors")).json()) as ObservationsResponse;
    expect(searched.matching).toBe(1);
    expect(searched.emitters[0]!.bestAt).toMatchObject({ lat: 48.7152, lon: 6.2046, accM: 6 });
  });

  test("CSV : point-virgule, BOM, cellules protégées", async () => {
    const response = await api("/api/observations.csv");
    expect(response.headers.get("content-type")).toContain("text/csv");
    const bytes = new Uint8Array(await response.arrayBuffer());
    expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);
    const text = new TextDecoder().decode(bytes).replace(/^﻿/, "");
    const lines = text.trim().split("\r\n");
    expect(lines[0]!.startsWith("type;adresse;adresse_aleatoire;nom")).toBe(true);
    expect(lines).toHaveLength(5);
    expect(text).toContain(`"Montre; bureau"`);
    expect(text).toContain(`"'=HYPERLINK(""x"")"`);
    expect(text).toContain("-61");
  });

  test("journal brut du jour, jour invalide refusé", async () => {
    const response = await api("/api/observations/journal");
    expect(response.status).toBe(200);
    const line = JSON.parse((await response.text()).trim().split("\n")[0]!);
    expect(line).toMatchObject({ nodeId: "phone-wifi", nodeName: "Téléphone Wi-Fi", observer: { lat: 48.7152, lon: 6.2046, accM: 6 } });
    expect((await api("/api/observations/journal?jour=../../x")).status).toBe(400);
    expect((await api("/api/observations/journal?jour=2001-01-01")).status).toBe(404);
  });

  test("purge : index et fichiers effacés, annoncée", async () => {
    const response = await api("/api/observations", { method: "DELETE" });
    expect(await response.json()).toEqual({ emitters: 4, files: 1 });
    const after = (await (await api("/api/observations")).json()) as ObservationsResponse;
    expect(after.summary.total).toBe(0);
    expect(existsSync(join(sessionsDir, "observations", after.summary.journal.file))).toBe(false);
    expect(running.hub.live.events.recent().some((entry) => entry.text.startsWith("Journal d'écoute purgé"))).toBe(true);
  });
});
