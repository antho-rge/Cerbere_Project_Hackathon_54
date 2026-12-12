import { describe, expect, test } from "bun:test";
import { placeLabels, labelBox, overlaps, type LabelItem } from "../../src/client/map/labelPlacement.ts";
import { navigationFrom, navigationUrl, neighbourIndex } from "../../src/client/state/navigation.ts";
import { isAuthRefusal, resolveToken, withToken } from "../../src/client/state/token.ts";
import { commandsFor, pairingPhoneUrl } from "../../src/client/state/agentCommands.ts";

describe("onglets dans l'adresse", () => {
  test("onglet de premier niveau", () => {
    expect(navigationFrom(new URLSearchParams("onglet=drones"))).toEqual({ sheet: "drones", panel: "pistes" });
    expect(navigationFrom(new URLSearchParams("onglet=carte&panneau=journal"))).toEqual({ sheet: "carte", panel: "journal" });
  });

  test("anciennes valeurs reprises", () => {
    expect(navigationFrom(new URLSearchParams("onglet=noeuds")).sheet).toBe("agents");
    expect(navigationFrom(new URLSearchParams("onglet=simulation"))).toEqual({ sheet: "carte", panel: "simulation" });
    expect(navigationFrom(new URLSearchParams("onglet=nimporte"))).toEqual({ sheet: "carte", panel: "pistes" });
  });

  test("adresse réécrite sans perdre les autres paramètres", () => {
    const url = new URL(navigationUrl("http://h/?version=nuit&jeton=abc&panneau=journal", { sheet: "taches", panel: "journal" }));
    expect(url.searchParams.get("onglet")).toBe("taches");
    expect(url.searchParams.get("panneau")).toBeNull();
    expect(url.searchParams.get("jeton")).toBe("abc");
    expect(url.searchParams.get("version")).toBe("nuit");
  });

  test("flèches du clavier, en boucle", () => {
    expect(neighbourIndex(3, 4, "ArrowRight")).toBe(0);
    expect(neighbourIndex(0, 4, "ArrowLeft")).toBe(3);
    expect(neighbourIndex(2, 4, "Home")).toBe(0);
    expect(neighbourIndex(2, 4, "End")).toBe(3);
    expect(neighbourIndex(2, 4, "a")).toBeNull();
  });
});

describe("jeton", () => {
  test("l'adresse l'emporte sur le jeton gardé", () => {
    expect(resolveToken(new URLSearchParams("jeton=neuf"), "ancien")).toBe("neuf");
    expect(resolveToken(new URLSearchParams(""), "ancien")).toBe("ancien");
    expect(resolveToken(new URLSearchParams(""), "  ")).toBeNull();
  });

  test("ajouté aux chemins et aux adresses complètes", () => {
    expect(withToken("/api/catalogue", "a b")).toBe("/api/catalogue?jeton=a+b");
    expect(withToken("/api/info?x=1", "k")).toBe("/api/info?x=1&jeton=k");
    expect(withToken("https://h:8780/?vue=operateur", "k")).toBe("https://h:8780/?vue=operateur&jeton=k");
    expect(withToken("/api/info", null)).toBe("/api/info");
  });

  test("lien d'appairage du téléphone", () => {
    expect(new URL(pairingPhoneUrl("http://h/", "p-1", "Alpha", "k")).searchParams.get("jeton")).toBe("k");
    expect(new URL(pairingPhoneUrl("http://h/", "p-1", "Alpha")).searchParams.has("jeton")).toBe(false);
  });

  test("jeton passé à la commande du PC Wi-Fi", () => {
    const target = { agentClass: "pc-wifi" as const, serverUrl: "http://h:8780/", pcNodeId: "pc-1", phoneNodeId: "p-1", name: "Alpha", token: "k54" };
    expect(commandsFor(target)[0]!.lines[0]).toContain("--jeton k54 ble");
    expect(commandsFor({ ...target, token: null })[0]!.lines[0]).not.toContain("--jeton");
  });

  test("refus reconnu dans le message du serveur", () => {
    expect(isAuthRefusal("jeton refusé : connexion fermée")).toBe(true);
    expect(isAuthRefusal("commande refusée : moveAgent")).toBe(false);
  });
});

function item(id: string, x: number, y: number, priority: number, labelW = 80): LabelItem {
  return { id, x, y, symbolW: 30, symbolH: 30, labelW, labelH: 16, priority };
}

describe("placement des étiquettes", () => {
  const bounds = { x: 0, y: 0, w: 800, h: 600 };

  test("une étiquette seule va à droite", () => {
    expect(placeLabels([item("a", 100, 100, 1)], bounds).get("a")).toBe("droite");
  });

  test("deux symboles côte à côte : les étiquettes s'écartent l'une de l'autre", () => {
    const placements = placeLabels([item("a", 300, 300, 10), item("b", 340, 300, 1)], bounds);
    expect(placements.get("a")).toBe("gauche");
    expect(placements.get("b")).toBe("droite");
  });

  test("aucune étiquette placée n'en recouvre une autre", () => {
    const crowd = Array.from({ length: 12 }, (_, index) => item(`n${index}`, 300 + (index % 4) * 12, 300 + Math.floor(index / 4) * 10, index));
    const placements = placeLabels(crowd, bounds);
    const boxes = crowd.flatMap((entry) => {
      const placement = placements.get(entry.id)!;
      return placement === "cache" ? [] : [labelBox(entry, placement)];
    });
    for (let i = 0; i < boxes.length; i += 1) for (let j = i + 1; j < boxes.length; j += 1) expect(overlaps(boxes[i]!, boxes[j]!)).toBe(false);
    expect([...placements.values()]).toContain("cache");
  });

  test("au bord droit, l'étiquette passe à gauche", () => {
    expect(placeLabels([item("a", 790, 300, 1)], bounds).get("a")).toBe("gauche");
  });

  test("l'élément en vue garde toujours son étiquette", () => {
    const placements = placeLabels([{ ...item("a", 300, 300, 1), isMandatory: true }], bounds, [{ x: 0, y: 0, w: 800, h: 600 }]);
    expect(placements.get("a")).not.toBe("cache");
  });
});
