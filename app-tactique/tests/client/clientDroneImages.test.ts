import { describe, expect, test } from "bun:test";
import { existsSync, statSync } from "node:fs";
import { join } from "node:path";
import { droneCategory, findDroneImage, normalizeName, parseManifest, vendorKey } from "../../src/client/state/droneImages.ts";

const PUBLIC_DRONES = join(import.meta.dir, "../../public/drones");
const manifest = parseManifest(await Bun.file(join(PUBLIC_DRONES, "manifest.json")).json());
const idOf = (vendor: string | null, model: string | null) => findDroneImage(manifest, { vendor, model })?.id ?? null;

describe("normalisation des noms", () => {
  test("sépare lettres et chiffres et retire la ponctuation", () => {
    expect(normalizeName("Mini3 Pro")).toBe("mini 3 pro");
    expect(normalizeName("DJI Mavic 3 Pro (512 GB)")).toBe("dji mavic 3 pro");
    expect(normalizeName("AR.Drone 2.0")).toBe("ar drone 2 0");
  });

  test("ramène les raisons sociales à une famille", () => {
    expect(vendorKey("SZ DJI Technology Co., Ltd")).toBe("dji");
    expect(vendorKey("Parrot SA")).toBe("parrot");
    expect(vendorKey("Autel Robotics")).toBe("autel");
    expect(vendorKey(null)).toBeNull();
  });
});

describe("image d'un modèle", () => {
  test("reconnaît les variantes d'un même modèle", () => {
    expect(idOf("DJI", "Mavic 3")).toBe("dji-mavic-3");
    expect(idOf("DJI", "DJI Mavic 3 Pro")).toBe("dji-mavic-3");
    expect(idOf("DJI", "M3")).toBe("dji-mavic-3");
    expect(idOf(null, "DJI Mavic 3 Classic")).toBe("dji-mavic-3");
    expect(idOf("DJI", "Mavic 3 Pro Cine")).toBe("dji-mavic-3");
  });

  test("distingue la version thermique", () => {
    expect(idOf("DJI", "M3T")).toBe("dji-mavic-3-thermal");
    expect(idOf("DJI", "Mavic 3T")).toBe("dji-mavic-3-thermal");
  });

  test("ne confond pas les générations voisines", () => {
    expect(idOf("DJI", "Mavic 2 Pro")).toBeNull();
    expect(idOf("DJI", "Mini 5 Pro")).toBeNull();
    expect(idOf("DJI", "Mini3 Pro")).toBe("dji-mini-3-pro");
    expect(idOf("DJI", "Mini 4 Pro")).toBe("dji-mini-4-pro");
  });

  test("tient compte du constructeur", () => {
    expect(idOf("Parrot", "Anafi")).toBe("parrot-anafi");
    expect(idOf("Parrot", "Anafi Ai")).toBe("parrot-anafi-ai");
    expect(idOf("Autel Robotics", "EVO II V3")).toBe("autel-evo-2");
    expect(idOf("Ryze", "Tello EDU")).toBe("ryze-tello");
    expect(idOf("DJI", "Tello")).toBe("ryze-tello");
    expect(idOf("Autel Robotics", "Anafi")).toBeNull();
    expect(idOf("DJI", "Matrice 30T")).toBe("dji-matrice-30");
    expect(idOf("DJI", "M350 RTK")).toBe("dji-matrice-300");
  });

  test("ne propose rien sans modèle", () => {
    expect(idOf("DJI", null)).toBeNull();
    expect(findDroneImage(null, { vendor: "DJI", model: "Mavic 3" })).toBeNull();
  });
});

describe("silhouette de repli", () => {
  test("choisit une catégorie à partir des indices", () => {
    expect(droneCategory({ signature: "elrs" }, null)).toBe("fpv");
    expect(droneCategory({ protocolId: "wifi-jouet" }, null)).toBe("grand-public");
    expect(droneCategory({ vendor: "DJI", model: "Matrice 4T" }, null)).toBe("professionnel");
    expect(droneCategory({ vendor: "AgEagle", model: "eBee X series" }, null)).toBe("aile-fixe");
    expect(droneCategory({}, null)).toBe("inconnu");
  });
});

describe("fichiers servis", () => {
  test("chaque image existe, pèse 200 ko au plus et porte un crédit", () => {
    expect(manifest.images.length).toBeGreaterThan(20);
    for (const image of manifest.images) {
      const path = join(PUBLIC_DRONES, image.file);
      expect(existsSync(path)).toBe(true);
      expect(statSync(path).size).toBeLessThanOrEqual(200 * 1024);
      expect(image.author.length).toBeGreaterThan(0);
      expect(image.license.length).toBeGreaterThan(0);
      expect(image.source).toStartWith("https://commons.wikimedia.org/");
    }
  });
});
