import { describe, expect, test } from "bun:test";
import { commandsFor, isLocalOnly, pairingPhoneUrl, socketUrlOf } from "../../src/client/state/agentCommands.ts";
import { buildRegistration, choiceFromParam, helloClassFor, shortId, viewFor } from "../../src/client/state/registration.ts";

describe("enregistrement", () => {
  test("vue ouverte selon le choix et l'écran", () => {
    expect(viewFor("phone-wifi", false)).toBe("operateur");
    expect(viewFor("ui", true)).toBe("commandement");
    expect(viewFor("pc-wifi", true)).toBe("operateur");
    expect(viewFor("sdr-wide", false)).toBe("commandement");
  });

  test("classe annoncée dans hello", () => {
    expect(helloClassFor("phone-wifi", "operateur")).toBe("phone-wifi");
    expect(helloClassFor("ui", "commandement")).toBe("ui");
    expect(helloClassFor("pc-wifi", "operateur")).toBeUndefined();
    expect(helloClassFor("pose", "operateur")).toBeUndefined();
  });

  test("un PC choisi depuis un téléphone est apparié à ce téléphone", () => {
    const registration = buildRegistration("pc-wifi", "p-1234", true, null);
    expect(registration.phoneNodeId).toBe("p-1234");
    expect(registration.pcNodeId).toMatch(/^pc-[0-9a-f]{4}$/);
  });

  test("le même choix garde les identifiants déjà donnés", () => {
    const first = buildRegistration("sdr-wide", "u-1", false, null);
    const again = buildRegistration("sdr-wide", "u-1", false, first);
    expect(again).toEqual(first);
  });

  test("alias d'adresse", () => {
    expect(choiceFromParam("ecran")).toBe("ui");
    expect(choiceFromParam("telephone")).toBe("phone-wifi");
    expect(choiceFromParam("inconnu")).toBeNull();
    expect(shortId("p", () => 0.5)).toBe("p-8000");
  });
});

describe("commande du PC", () => {
  const target = { serverUrl: "https://abc.trycloudflare.com/", pcNodeId: "sdr-0a1b", phoneNodeId: "p-77aa", name: "Alpha SDR" };

  test("adresse WebSocket tirée de l'adresse du serveur", () => {
    expect(socketUrlOf("http://192.168.1.10:8780")).toBe("ws://192.168.1.10:8780/ws");
    expect(socketUrlOf("https://abc.trycloudflare.com/")).toBe("wss://abc.trycloudflare.com/ws");
    expect(isLocalOnly("http://localhost:8780")).toBe(true);
    expect(isLocalOnly("http://192.168.1.10:8780")).toBe(false);
  });

  test("HackRF : serveur, identifiant et appairage pré-remplis", () => {
    const [first] = commandsFor({ ...target, agentClass: "sdr-wide" });
    const line = first!.lines.join(" ");
    expect(line).toContain("--source hackrf");
    expect(line).toContain("--serveur wss://abc.trycloudflare.com/ws");
    expect(line).toContain("--id sdr-0a1b");
    expect(line).toContain("--apparie p-77aa");
    expect(line).toContain('--nom "Alpha SDR"');
    expect(line).toContain("--tls-non-verifie");
  });

  test("carte Wi-Fi : noeud-rid avec --node-id", () => {
    const commands = commandsFor({ ...target, agentClass: "pc-wifi", serverUrl: "http://10.0.0.2:8780" });
    expect(commands[0]!.lines[0]).toBe('uv run noeud-rid --serveur ws://10.0.0.2:8780/ws --node-id sdr-0a1b --nom "Alpha SDR" --apparie p-77aa ble');
  });

  test("QR du téléphone de position", () => {
    const url = new URL(pairingPhoneUrl("http://10.0.0.2:8780/?vue=commandement", "p-77aa", "Alpha"));
    expect(url.searchParams.get("agent")).toBe("pose");
    expect(url.searchParams.get("noeud")).toBe("p-77aa");
    expect(url.searchParams.get("vue")).toBe("operateur");
  });
});
