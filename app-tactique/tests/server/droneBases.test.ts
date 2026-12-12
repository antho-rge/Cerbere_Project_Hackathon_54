import { expect, test } from "bun:test";
import networkRules from "../../src/server/drones/bases/reseaux.json";
import { createDroneBases, droneBases, isLocallyAdministered } from "../../src/server/drones/droneBases.ts";
import { identityLabel, mergeIdentity } from "../../src/shared/droneIdentity.ts";

test("numéro de série : plus long préfixe, insensible à la casse et aux espaces", () => {
  expect(droneBases.bySerial("1581F5FJD239C00DW22E")?.vendor).toBe("DJI");
  expect(droneBases.bySerial("  1581f5fjd239c00dw22e ")).toEqual(droneBases.bySerial("1581F5FJD239C00DW22E"));
  expect(droneBases.bySerial("1581F5FJD239C00DW22E")?.model).not.toBeNull();
});

test("numéro de série : le code constructeur seul donne le constructeur s'il est unique", () => {
  expect(droneBases.bySerial("1581")).toEqual({ vendor: "DJI", model: null });
  expect(droneBases.bySerial("1581ZZZZZZZZ")).toEqual({ vendor: "DJI", model: null });
  expect(droneBases.bySerial("ZZZZ123")).toBeNull();
  expect(droneBases.bySerial("")).toBeNull();
  expect(droneBases.bySerial(null)).toBeNull();
});

test("numéro de série : un code partagé par deux constructeurs ne donne rien", () => {
  const bases = createDroneBases(
    [
      { prefix: "ABCD1", makerCode: "ABCD", vendor: "Alpha", model: "Un" },
      { prefix: "ABCD2", makerCode: "ABCD", vendor: "Bravo", model: "Deux" },
      { prefix: "WXYZ1", makerCode: "WXYZ", vendor: "Charlie", model: "Trois" },
      { prefix: "WXYZ12", makerCode: "WXYZ", vendor: "Charlie", model: "Quatre" },
    ],
    [],
    [],
  );
  expect(bases.bySerial("ABCD9")).toBeNull();
  expect(bases.bySerial("ABCD2X")).toEqual({ vendor: "Bravo", model: "Deux" });
  expect(bases.bySerial("WXYZ123")).toEqual({ vendor: "Charlie", model: "Quatre" });
  expect(bases.bySerial("WXYZ9")).toEqual({ vendor: "Charlie", model: null });
});

test("adresse MAC : plus long préfixe, rien pour une adresse administrée localement", () => {
  expect(droneBases.byMac("60:60:1f:12:34:56")).toEqual({ vendor: "DJI", model: null });
  expect(droneBases.byMac("60-60-1F-12-34-56")).toEqual({ vendor: "DJI", model: null });
  expect(droneBases.byMac("8e:bf:ea:8f:8e:3c")).toBeNull();
  expect(droneBases.byMac("00:00:00:00:00:01")).toBeNull();
  const bases = createDroneBases([], [{ prefix: "a1b2c3", vendor: "Court" }, { prefix: "a1b2c3d", vendor: "Long" }], []);
  expect(bases.byMac("a1:b2:c3:d4:00:00")?.vendor).toBe("Long");
  expect(bases.byMac("a1:b2:c3:e4:00:00")?.vendor).toBe("Court");
});

test("bit administré localement", () => {
  expect(isLocallyAdministered("8e:bf:ea:8f:8e:3c")).toBe(true);
  expect(isLocallyAdministered("02:00:00:00:00:00")).toBe(true);
  expect(isLocallyAdministered("60:60:1f:12:34:56")).toBe(false);
  expect(isLocallyAdministered(null)).toBe(false);
});

test("nom de réseau : règle Kismet, préfixe MAC qui confirme ou non", () => {
  const plain = droneBases.byNetwork("Mavic_Air_1234");
  expect(plain?.vendor).toBe("DJI");
  expect(plain?.ruleId).toBe("dji_mavic");
  expect(plain?.isMacConfirmed).toBe(false);
  expect(droneBases.byNetwork("Mavic_Air_1234", "60:60:1f:00:00:01")?.isMacConfirmed).toBe(true);
  expect(droneBases.byNetwork("Spark-RC-1234")?.model).toBe("Spark RC");
  expect(droneBases.byNetwork("Spark-1234")?.model).toBe("Spark");
  expect(droneBases.byNetwork("Propel HD Video Drone", "28:f3:66:00:00:01")?.ruleId).toBe("propel_hd_2");
  expect(droneBases.byNetwork("ESSAI54-FAUX-DRONE")).toBeNull();
  expect(droneBases.byNetwork("")).toBeNull();
});

test("un préfixe MAC de puce générique ne vaut rien sans le nom de réseau", () => {
  expect(droneBases.byMac("4c:0f:c7:00:00:01")).toBeNull();
  expect(droneBases.byNetwork("YD-UFO-12", "4c:0f:c7:00:00:01")?.isMacConfirmed).toBe(true);
});

test("toutes les expressions des règles compilent, une expression invalide est écartée", () => {
  expect(droneBases.invalidRuleIds).toEqual([]);
  expect(droneBases.ruleCount).toBe(networkRules.length);
  const bases = createDroneBases([], [], [
    { id: "casse", vendor: "X", model: null, ssidPattern: "([", macPrefix: null },
    { id: "bonne", vendor: "Y", model: null, ssidPattern: "^Y-", macPrefix: null },
  ]);
  expect(bases.invalidRuleIds).toEqual(["casse"]);
  expect(bases.byNetwork("Y-1")?.ruleId).toBe("bonne");
  expect(bases.byNetwork("([")).toBeNull();
});

test("identification : série, puis nom de réseau, puis préfixe MAC", () => {
  expect(droneBases.identify({ ssid: "Bebop2-9", mac: "60:60:1f:00:00:01" })).toEqual({ vendor: "Parrot", model: "Bebop 2" });
  expect(droneBases.identify({ ssid: "inconnu-42", mac: "60:60:1f:00:00:01" })).toEqual({ vendor: "DJI", model: null });
  expect(droneBases.identify({ uasId: "1581F5FJD239C00DW22E", mac: "60:60:1f:00:00:01" })?.vendor).toBe("DJI");
  expect(droneBases.identify({ ssid: "ESSAI54-FAUX-DRONE", mac: "8e:bf:ea:8f:8e:3c" })).toBeNull();
});

test("ce que fournit l'agent garde la priorité, « inconnu » ne compte pas", () => {
  expect(mergeIdentity({ vendor: "Parrot", model: "Anafi" }, { vendor: "DJI", model: "Mavic" })).toEqual({ vendor: "Parrot", model: "Anafi" });
  expect(mergeIdentity({ vendor: "DJI", model: "inconnu" }, { vendor: "DJI", model: "M3T" })).toEqual({ vendor: "DJI", model: "M3T" });
  expect(mergeIdentity({ vendor: "Parrot", model: null }, { vendor: "DJI", model: "Mavic" })).toEqual({ vendor: "Parrot", model: null });
  expect(mergeIdentity({ vendor: "", model: "" }, null)).toBeNull();
  expect(identityLabel({ vendor: "DJI", model: "Mavic 3" })).toBe("DJI Mavic 3");
  expect(identityLabel({ vendor: "DJI", model: "DJI Mini 4 Pro" })).toBe("DJI Mini 4 Pro");
});
