import { describe, expect, test } from "bun:test";
import type { JournalEntry } from "../../src/shared/protocol.ts";
import { entriesFromEvents, filterEntries, journalQuery, journalTarget, kindLabel, kindsOf, parseJournal } from "../../src/client/state/journal.ts";

const entry = (patch: Partial<JournalEntry>): JournalEntry => ({ t: 1, level: "info", kind: "poste", text: "", trackId: null, nodeId: null, droneId: null, ...patch });

describe("journal", () => {
  test("retombe sur les événements de l'état, le plus récent d'abord", () => {
    const entries = entriesFromEvents([
      { t: 1, level: "info", text: "a" },
      { t: 2, level: "alert", text: "b" },
    ]);
    expect(entries.map((item) => item.text)).toEqual(["b", "a"]);
    expect(entries[0]?.trackId).toBeNull();
  });

  test("filtre par niveau, type et texte", () => {
    const list = [
      entry({ level: "alert", kind: "piste", text: "Drone confirmé", trackId: "k-7" }),
      entry({ level: "info", kind: "poste", text: "SDR Est connecté", nodeId: "n-2" }),
      entry({ level: "detection", kind: "piste", text: "Nouvelle piste" }),
    ];
    expect(filterEntries(list, { level: "alert", kind: "tous", text: "" })).toHaveLength(1);
    expect(filterEntries(list, { level: "tous", kind: "piste", text: "" })).toHaveLength(2);
    expect(filterEntries(list, { level: "tous", kind: "tous", text: "sdr est" })[0]?.nodeId).toBe("n-2");
    expect(filterEntries(list, { level: "tous", kind: "tous", text: "k-7" })).toHaveLength(1);
    expect(kindsOf(list)).toEqual(["piste", "poste"]);
  });

  test("construit la requête sans paramètre vide", () => {
    expect(journalQuery({ level: "tous", kind: "tous", text: " " }, 200)).toBe("limit=200");
    expect(journalQuery({ level: "alert", kind: "piste", text: "dji" }, 50)).toBe("level=alert&kind=piste&q=dji&limit=50");
  });

  test("désigne la cible d'un clic", () => {
    expect(journalTarget(entry({ trackId: "k-1", nodeId: "n-1" }))).toEqual({ kind: "piste", id: "k-1" });
    expect(journalTarget(entry({ droneId: "d-1" }))).toEqual({ kind: "drone", id: "d-1" });
    expect(journalTarget(entry({ nodeId: "n-1" }))).toEqual({ kind: "poste", id: "n-1" });
    expect(journalTarget(entry({}))).toBeNull();
  });

  test("lit une réponse incomplète sans planter", () => {
    expect(parseJournal({ entries: [{ t: 5, text: "x" }, { nope: true }] })).toEqual({ entries: [entry({ t: 5, text: "x", kind: "événement" })], total: 1 });
    expect(parseJournal(null)).toEqual({ entries: [], total: 0 });
    expect(kindLabel("track-confirmed")).toBe("Piste confirmée");
    expect(kindLabel("autre_chose")).toBe("Autre chose");
  });
});
