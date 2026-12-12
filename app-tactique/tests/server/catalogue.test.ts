import { expect, test } from "bun:test";
import { existsSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fallbackCatalogue } from "../../src/server/catalogue/fallbackCatalogue.ts";
import { identifyProtocol } from "../../src/server/catalogue/identifyProtocol.ts";
import { loadCatalogue } from "../../src/server/catalogue/loadCatalogue.ts";
import { DEFAULT_CATALOGUE_PATH } from "../../src/server/server.ts";

const NO_EVIDENCE = { macs: [], ssids: [], labels: [], uasIds: [], transports: [], signatures: [], freqsHz: [] };

test("catalogue absent : le serveur prend le catalogue de secours", () => {
  const { catalogue, warning } = loadCatalogue(join(tmpdir(), "inexistant", "catalogue.json"));
  expect(catalogue.source).toBe("secours");
  expect(catalogue.sheets.map((sheet) => sheet.id)).toEqual(["dji-ocusync", "parrot-wifi", "remote-id", "inconnu"]);
  expect(warning).toContain("absent");
});

test("catalogue invalide : secours aussi", () => {
  const directory = mkdtempSync(join(tmpdir(), "catalogue-"));
  writeFileSync(join(directory, "illisible.json"), "{ pas du json");
  writeFileSync(join(directory, "vide.json"), JSON.stringify({ version: 1, fiches: [{ sans: "id" }] }));
  expect(loadCatalogue(join(directory, "illisible.json")).catalogue.source).toBe("secours");
  expect(loadCatalogue(join(directory, "vide.json")).catalogue.source).toBe("secours");
});

test("catalogue présent : les fiches du fichier sont chargées telles quelles", () => {
  const directory = mkdtempSync(join(tmpdir(), "catalogue-"));
  const path = join(directory, "catalogue.json");
  writeFileSync(path, JSON.stringify({ version: 1, fiches: [{ id: "essai", nom: "Essai", constructeur: "X", faiblesses: [{}, {}], empreintes: { wifi: { ouis: ["AA:BB:CC"], ssidMotifs: ["(invalide"] } } }] }));
  const { catalogue, warning } = loadCatalogue(path);
  expect(warning).toBeNull();
  expect(catalogue.source).toBe("fichier");
  expect(catalogue.sheets[0]!.weaknessCount).toBe(2);
  expect(catalogue.sheets[0]!.ssidPatterns).toEqual([]);
  expect(identifyProtocol(catalogue, { ...NO_EVIDENCE, macs: ["aa:bb:cc:01:02:03"] })?.sheet.id).toBe("essai");
});

test("le vrai catalogue de l'équipe se charge s'il est là", () => {
  if (!existsSync(DEFAULT_CATALOGUE_PATH)) return;
  const { catalogue } = loadCatalogue(DEFAULT_CATALOGUE_PATH);
  expect(catalogue.source).toBe("fichier");
  expect(catalogue.sheets.length).toBeGreaterThan(4);
  const dji = identifyProtocol(catalogue, { ...NO_EVIDENCE, uasIds: ["1581F5FJD0000000001X"], transports: ["ble4"], freqsHz: [5_745_000_000] });
  expect(dji?.sheet.maker).toBe("DJI");
});

test("règle d'identification : SSID, constructeur du Remote ID, signature seule insuffisante", () => {
  const catalogue = fallbackCatalogue();
  expect(identifyProtocol(catalogue, { ...NO_EVIDENCE, ssids: ["ANAFI-1234567"] })?.sheet.id).toBe("parrot-wifi");
  expect(identifyProtocol(catalogue, { ...NO_EVIDENCE, uasIds: ["1581F5FJD0000000001X"] })?.sheet.id).toBe("dji-ocusync");
  expect(identifyProtocol(catalogue, { ...NO_EVIDENCE, signatures: ["wifi"], freqsHz: [2_437_000_000] })).toBeNull();
  expect(identifyProtocol(catalogue, { ...NO_EVIDENCE, signatures: ["dji"], freqsHz: [5_745_000_000] })?.sheet.id).toBe("dji-ocusync");
  expect(identifyProtocol(catalogue, { ...NO_EVIDENCE, transports: ["ble4"], freqsHz: [2_440_000_000] })?.sheet.id).toBe("remote-id");
});
