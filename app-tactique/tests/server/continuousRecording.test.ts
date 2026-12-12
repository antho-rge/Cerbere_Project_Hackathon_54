import { afterEach, expect, setSystemTime, test } from "bun:test";
import { mkdtempSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Hub } from "../../src/server/hub.ts";

const folders: string[] = [];

function sessionsFolder(): string {
  const folder = mkdtempSync(join(tmpdir(), "enregistrement-continu-"));
  folders.push(folder);
  return folder;
}

function sessionFiles(folder: string): string[] {
  return readdirSync(folder).filter((name) => name.startsWith("session-")).sort();
}

afterEach(() => {
  setSystemTime();
  for (const folder of folders.splice(0)) rmSync(folder, { recursive: true, force: true });
});

test("l'enregistrement continu ouvre un nouveau fichier quand le précédent est assez long et assez rempli", () => {
  const folder = sessionsFolder();
  setSystemTime(new Date(2026, 11, 12, 21, 0, 0));
  const hub = new Hub({ sessionsDir: folder, continuousRecording: { fileMs: 60_000, minMessages: 0 } });
  hub.startContinuousRecording();
  hub.step();
  expect(sessionFiles(folder)).toHaveLength(1);
  setSystemTime(new Date(2026, 11, 12, 21, 1, 5));
  hub.step();
  expect(sessionFiles(folder)).toHaveLength(2);
  expect(hub.recorder?.file.endsWith(sessionFiles(folder)[1]!)).toBe(true);
  hub.stop();
});

test("un fichier presque vide n'est pas remplacé", () => {
  const folder = sessionsFolder();
  setSystemTime(new Date(2026, 11, 12, 21, 0, 0));
  const hub = new Hub({ sessionsDir: folder, continuousRecording: { fileMs: 60_000, minMessages: 10 } });
  hub.startContinuousRecording();
  setSystemTime(new Date(2026, 11, 12, 23, 0, 0));
  hub.step();
  expect(sessionFiles(folder)).toHaveLength(1);
  hub.stop();
});

test("arrêter l'enregistrement à la main coupe aussi le mode continu", () => {
  const folder = sessionsFolder();
  setSystemTime(new Date(2026, 11, 12, 21, 0, 0));
  const hub = new Hub({ sessionsDir: folder, continuousRecording: { fileMs: 60_000, minMessages: 0 } });
  hub.startContinuousRecording();
  hub.control({ action: "stopRecording" }, null);
  setSystemTime(new Date(2026, 11, 12, 21, 5, 0));
  hub.step();
  expect(hub.recorder).toBeNull();
  expect(sessionFiles(folder)).toHaveLength(1);
  hub.stop();
});
