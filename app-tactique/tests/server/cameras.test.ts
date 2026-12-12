import { afterAll, describe, expect, test } from "bun:test";
import { existsSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { CameraBook } from "../../src/server/cameras/cameraBook.ts";
import { cameraIdFromName } from "../../src/server/cameras/cameraIds.ts";
import { CAMERAS_FILE, FileCameraStore } from "../../src/server/cameras/cameraStore.ts";
import { CameraWatch } from "../../src/server/cameras/cameraWatch.ts";
import { EventLog } from "../../src/server/events.ts";
import { Hub, type Client } from "../../src/server/hub.ts";
import { JournalBook } from "../../src/server/journal/journalBook.ts";
import { journalQueryFrom } from "../../src/server/journal/journalQuery.ts";
import { startServer, type RunningServer } from "../../src/server/server.ts";
import { destination } from "../../src/shared/geo.ts";
import { CAMERA_MAX_COUNT, type CameraPost, type ServerMessage, type StateMessage, type TrackState } from "../../src/shared/protocol.ts";

const IPHONE = { name: "iPhone 15", lat: 48.8112639, lon: 7.837675, heightM: 1.2 };
const started: RunningServer[] = [];

afterAll(async () => {
  for (const running of started) await running.stop();
});

function temporaryDir(prefix: string): string {
  return mkdtempSync(join(tmpdir(), prefix));
}

test("identifiant tiré du nom, suffixé s'il est déjà pris", () => {
  expect(cameraIdFromName("iPhone 15")).toBe("iphone-15");
  expect(cameraIdFromName("Caméra Été / Nord")).toBe("camera-ete-nord");
  expect(cameraIdFromName("!!!")).toBe("camera");
  const book = new CameraBook();
  const ids = ["iPhone 15", "iPhone 15", "iphone 15"].map((name) => {
    const change = book.set({ ...IPHONE, name }, 1);
    return change.ok ? change.camera.cameraId : null;
  });
  expect(ids).toEqual(["iphone-15", "iphone-15-2", "iphone-15-3"]);
});

test("création avec défauts, modification qui garde les champs absents", () => {
  const book = new CameraBook();
  const created = book.set(IPHONE, 1_000);
  expect(created).toMatchObject({ ok: true, previous: null, camera: { cameraId: "iphone-15", headingDeg: null, hfovDeg: 65, rangeM: 150, heightM: 1.2, note: null, updatedT: 1_000 } });
  book.set({ cameraId: "iphone-15", ...IPHONE, headingDeg: 16.3, hfovDeg: 37, rangeM: 200, note: "calé sur le lampadaire" }, 2_000);
  const moved = book.set({ cameraId: "iphone-15", name: "iPhone 15", lat: 48.8113, lon: 7.8377 }, 3_000);
  expect(moved.ok && moved.camera).toEqual({ cameraId: "iphone-15", name: "iPhone 15", lat: 48.8113, lon: 7.8377, heightM: 1.2, headingDeg: 16.3, hfovDeg: 37, rangeM: 200, note: "calé sur le lampadaire", updatedT: 3_000 });
  const unknownId = book.set({ cameraId: "poteau-est", name: "Poteau", lat: 48.81, lon: 7.83 }, 4_000);
  expect(unknownId.ok && unknownId.camera.cameraId).toBe("poteau-est");
});

test("32 caméras au plus, la 33e est refusée sans rien changer", () => {
  const book = new CameraBook();
  for (let index = 0; index < CAMERA_MAX_COUNT; index += 1) expect(book.set({ ...IPHONE, name: `Cam ${index}` }, 1).ok).toBe(true);
  expect(book.set({ ...IPHONE, name: "De trop" }, 1)).toEqual({ ok: false, reason: "32 caméras au plus" });
  expect(book.all()).toHaveLength(CAMERA_MAX_COUNT);
  expect(book.set({ cameraId: "cam-3", ...IPHONE, name: "Cam 3" }, 2).ok).toBe(true);
});

test("liste triée par nom, remplacement complet, refus sans changement", () => {
  const book = new CameraBook();
  book.set({ ...IPHONE, name: "Redmi" }, 1);
  book.set({ cameraId: "redmi", name: "Redmi", lat: 48.8113889, lon: 7.8385, headingDeg: 339.1 }, 1);
  const replaced = book.replaceAll([{ name: "S20 FE", lat: 48.811149, lon: 7.837998 }, IPHONE, { name: "Redmi", lat: 48.8113889, lon: 7.8385, hfovDeg: 37 }, { name: "Redmi", lat: 1, lon: 1 }], 5);
  expect(replaced.ok && replaced.cameras.map((camera) => camera.cameraId)).toEqual(["iphone-15", "redmi", "redmi-2", "s20-fe"]);
  expect(book.get("redmi")).toMatchObject({ headingDeg: 339.1, hfovDeg: 37 });
  const refused = book.replaceAll([IPHONE, { name: "Mauvaise", lat: 200, lon: 0 }], 6);
  expect(refused).toEqual({ ok: false, reason: "caméra 2 : latitude hors limites" });
  expect(book.all()).toHaveLength(4);
  expect(book.replaceAll("rien", 7).ok).toBe(false);
});

test("persistance atomique et relecture au démarrage", () => {
  const path = join(temporaryDir("cameras-"), CAMERAS_FILE);
  const first = new CameraBook(new FileCameraStore(path));
  first.set({ ...IPHONE, headingDeg: 16.3, hfovDeg: 37, rangeM: 200 }, 10);
  first.set({ name: "S20 FE", lat: 48.811149, lon: 7.837998 }, 11);
  expect(existsSync(`${path}.tmp`)).toBe(false);
  expect((JSON.parse(readFileSync(path, "utf8")) as CameraPost[]).map((camera) => camera.cameraId)).toEqual(["iphone-15", "s20-fe"]);
  const second = new CameraBook(new FileCameraStore(path));
  expect(second.get("iphone-15")).toMatchObject({ headingDeg: 16.3, hfovDeg: 37, rangeM: 200, heightM: 1.2 });
  second.remove("s20-fe");
  expect(new CameraBook(new FileCameraStore(path)).all().map((camera) => camera.cameraId)).toEqual(["iphone-15"]);
});

function watchSetup() {
  let now = 0;
  const events = new EventLog(() => now);
  const journal = new JournalBook();
  events.subscribe((entry) => journal.append(entry));
  const watch = new CameraWatch(events);
  const camera: CameraPost = { cameraId: "iphone-15", ...IPHONE, headingDeg: 350, hfovDeg: 37, rangeM: 200, note: null, updatedT: 0 };
  const trackAt = (azimuthDeg: number, distance: number, patch: Partial<TrackState> = {}): TrackState => {
    const point = destination(IPHONE.lat, IPHONE.lon, azimuthDeg, distance);
    return { trackId: "k-2", freqHz: 5.8e9, signature: "dji", confirmedBy: [], estimate: { lat: point.lat, lon: point.lon, cep50M: 60, cep90M: 120 }, heatmap: null, status: "confirmed", ...patch };
  };
  const kinds = (kind: string) => journal.query(journalQueryFrom(new URLSearchParams(`kind=${kind}`))).entries;
  const run = (track: TrackState, seconds: number) => {
    for (let second = 0; second < seconds; second += 1) {
      watch.observe(now, [track], [camera]);
      now += 1_000;
    }
  };
  return { watch, trackAt, kinds, run, camera };
}

test("hystérésis : entrée après 2 s dans le champ, sortie après 3 s dehors", () => {
  const { watch, trackAt, kinds, run } = watchSetup();
  const inside = trackAt(5, 38);
  const outside = trackAt(90, 38);
  run(inside, 2);
  expect(watch.sightingsOf("k-2")).toEqual([]);
  run(inside, 1);
  expect(watch.sightingsOf("k-2")).toEqual([{ cameraId: "iphone-15", distanceM: 38, offAxisDeg: 15 }]);
  run(outside, 1);
  run(inside, 1);
  run(outside, 3);
  expect(watch.sightingsOf("k-2")).toHaveLength(1);
  run(outside, 1);
  expect(watch.sightingsOf("k-2")).toEqual([]);
  expect(kinds("camera-enter").map((entry) => [entry.text, entry.level, entry.trackId])).toEqual([["Piste k-2 entre dans le champ de la caméra iPhone 15 (38 m, 15° à droite de l'axe)", "info", "k-2"]]);
  expect(kinds("camera-leave").map((entry) => entry.text)).toEqual(["Piste k-2 sort du champ de la caméra iPhone 15"]);
});

test("un passage bref dans le champ ne donne rien, une piste perdue sort du champ", () => {
  const { watch, trackAt, kinds, run } = watchSetup();
  run(trackAt(350, 50), 2);
  run(trackAt(90, 50), 1);
  run(trackAt(350, 50), 2);
  expect(kinds("camera-enter")).toHaveLength(0);
  run(trackAt(350, 50), 1);
  expect(watch.decorate(trackAt(350, 50)).inViewOf).toEqual([{ cameraId: "iphone-15", distanceM: 50, offAxisDeg: 0 }]);
  run(trackAt(350, 50, { status: "lost" }), 4);
  expect(watch.sightingsOf("k-2")).toEqual([]);
  expect(kinds("camera-leave")).toHaveLength(1);
});

function connect(hub: Hub): { client: Client; received: ServerMessage[] } {
  const received: ServerMessage[] = [];
  const client = hub.open({ send: (data) => received.push(JSON.parse(data) as ServerMessage), close: () => undefined });
  return { client, received };
}

test("commandes d'écran : création, modification, retrait, refus avec erreur, état diffusé", () => {
  const hub = new Hub({ sessionsDir: temporaryDir("cam-hub-"), seed: 1 });
  hub.stop();
  const screen = connect(hub);
  hub.receive(screen.client, { type: "hello", nodeId: "ui-1", name: "Écran PC", kind: "ui" });
  hub.receiveRaw(screen.client, JSON.stringify({ type: "control", command: { action: "setCamera", camera: IPHONE } }));
  hub.receive(screen.client, { type: "control", command: { action: "setCamera", camera: { cameraId: "iphone-15", ...IPHONE, headingDeg: 16.3 } } });
  hub.receive(screen.client, { type: "control", command: { action: "setCamera", camera: { ...IPHONE, hfovDeg: 200 } } });
  hub.receive(screen.client, { type: "control", command: { action: "removeCamera", cameraId: "absente" } });
  const errors = screen.received.flatMap((message) => (message.type === "error" ? [message.reason] : []));
  expect(errors).toEqual(["caméra refusée : angle de champ hors limites (1 à 179°)", "retrait refusé : caméra inconnue (absente)"]);
  const states = screen.received.filter((message): message is StateMessage => message.type === "state");
  expect(states.at(-1)!.cameras).toMatchObject([{ cameraId: "iphone-15", headingDeg: 16.3 }]);
  hub.receive(screen.client, { type: "control", command: { action: "removeCamera", cameraId: "iphone-15" } });
  expect(hub.live.state().cameras).toEqual([]);
  const texts = hub.live.events.recent().map((entry) => entry.text);
  expect(texts).toContain("Caméra « iPhone 15 » ajoutée par Écran PC");
  expect(texts).toContain("Caméra « iPhone 15 » modifiée par Écran PC, azimut 16°");
  expect(texts).toContain("Caméra « iPhone 15 » retirée par Écran PC");
});

describe("routes /api/cameras", async () => {
  const sessionsDir = temporaryDir("cam-api-");
  const token = "cam-54";
  const running = await startServer({ port: 0, hostname: "127.0.0.1", token, sessionsDir, cataloguePath: join(tmpdir(), "absent.json") });
  started.push(running);
  const base = `http://127.0.0.1:${running.server.port}/api/cameras`;
  const headers = { "x-jeton": token, "content-type": "application/json" };

  test("jeton exigé", async () => {
    expect((await fetch(base)).status).toBe(401);
    expect((await fetch(base, { method: "PUT", body: "{}" })).status).toBe(401);
  });

  test("PUT remplace la liste, GET la rend, le fichier est écrit", async () => {
    const body = { cameras: [IPHONE, { name: "S20 FE", lat: 48.811149, lon: 7.837998, headingDeg: 8 }] };
    const put = await fetch(base, { method: "PUT", headers, body: JSON.stringify(body) });
    expect(put.status).toBe(200);
    const got = (await (await fetch(base, { headers })).json()) as { cameras: CameraPost[] };
    expect(got.cameras.map((camera) => [camera.cameraId, camera.headingDeg])).toEqual([["iphone-15", null], ["s20-fe", 8]]);
    expect(existsSync(join(sessionsDir, CAMERAS_FILE))).toBe(true);
    expect(running.hub.live.state().cameras).toHaveLength(2);
  });

  test("PUT invalide : 400 et rien ne change", async () => {
    const put = await fetch(base, { method: "PUT", headers, body: JSON.stringify({ cameras: [{ name: "", lat: 0, lon: 0 }] }) });
    expect(put.status).toBe(400);
    expect(((await put.json()) as { error: string }).error).toBe("caméra 1 : nom vide");
    expect(((await (await fetch(base, { headers })).json()) as { cameras: CameraPost[] }).cameras).toHaveLength(2);
  });
});

test("pendant un rejeu, l'état diffusé porte les caméras du direct", () => {
  const sessionsDir = temporaryDir("cam-rejeu-");
  const hub = new Hub({ sessionsDir, seed: 1 });
  hub.stop();
  hub.live.setCamera(IPHONE, null);
  hub.startRecording();
  hub.stopRecording();
  const file = hub.live.events.recent().find((entry) => entry.text.startsWith("Enregistrement démarré"))!.text.split(" : ")[1]!;
  expect(hub.startReplay(file, 1)).toBe(true);
  expect(hub.active).not.toBe(hub.live);
  expect(hub.active.state().cameras?.map((camera) => camera.cameraId)).toEqual(["iphone-15"]);
  hub.live.setCamera({ ...IPHONE, name: "S20 FE" }, null);
  expect(hub.active.state().cameras).toHaveLength(2);
});
