import { describe, expect, test } from "bun:test";
import type { DroneRecord, SignalAnalysis, TrackState } from "../../src/shared/protocol.ts";
import type { CatalogueEntry } from "../../src/client/state/catalogue.ts";
import { analysisRows, catalogueCandidates, compassPoint, historySeries, identitySource, linkedDrone, motionText } from "../../src/client/state/trackDetail.ts";

function track(patch: Partial<TrackState> = {}): TrackState {
  return { trackId: "k-1", freqHz: 2_437_000_000, signature: "dji", confirmedBy: [], estimate: null, heatmap: null, ...patch };
}

describe("identité d'une piste", () => {
  test("dit d'où vient le modèle", () => {
    expect(identitySource(track({ vendor: "DJI", model: "Mavic 3", uasId: "1581F5FJD" }), null)?.text).toContain("Remote ID");
    expect(identitySource(track({ vendor: "Parrot", model: "Anafi", ssid: "ANAFI-1669965" }), null)?.text).toContain("ANAFI-1669965");
    expect(identitySource(track({ vendor: "DJI", mac: "60:60:1f:00:00:00" }), null)).toEqual({ text: "préfixe de l'adresse MAC, constructeur seulement", isModelKnown: false });
    expect(identitySource(track(), null)).toBeNull();
  });

  test("reprend l'identité du drone rattaché", () => {
    const drone = { droneId: "d-1", trackIds: ["k-1"], vendor: "DJI", model: "Mini 4 Pro", identifiers: { uasId: "1581F6", mac: null, ssid: null } } as unknown as DroneRecord;
    expect(linkedDrone(track(), [drone])).toBe(drone);
    expect(identitySource(track(), drone)?.isModelKnown).toBe(true);
  });
});

describe("analyse du signal", () => {
  test("ne garde que les grandeurs mesurées, en unités lisibles", () => {
    const analysis: SignalAnalysis = { t: 0, family: "dji-ocusync", label: "OFDM", confidence: 0.7, modulation: "ofdm", occupiedBwHz: 18_200_000, subcarrierHz: 15_000, symbolUs: 66.7, cpRatio: 0.07, dutyCycle: 0.93, burstMs: null, paprDb: 9.8 };
    expect(analysisRows(analysis)).toEqual([
      ["Modulation", "OFDM"],
      ["Largeur occupée", "18,2 MHz"],
      ["Sous-porteuses", "15 kHz"],
      ["Symbole", "66,7 µs"],
      ["Préfixe cyclique", "7 %"],
      ["Occupation du temps", "93 %"],
      ["Crête / moyenne", "9,8 dB"],
    ]);
  });
});

describe("déplacement", () => {
  test("écrit vitesse et cap, ou rien quand ils manquent", () => {
    expect(motionText({ speedMs: 12.4, courseDeg: 245 })).toBe("12 m/s vers 245° OSO");
    expect(motionText({ speedMs: 3.21, courseDeg: null })).toBe("3,2 m/s");
    expect(motionText({ speedMs: 0.2, courseDeg: 10 })).toBe("immobile");
    expect(motionText({})).toBeNull();
    expect(compassPoint(359)).toBe("N");
  });
});

describe("courbes", () => {
  test("regroupe les relevés par poste et calcule les bornes", () => {
    const series = historySeries([
      { t: 2_000, nodeId: "a", rssiDb: -60, snrDb: 20, rangeM: 300, lat: null, lon: null, errorM: null },
      { t: 1_000, nodeId: "a", rssiDb: -70, snrDb: 10, rangeM: null, lat: null, lon: null, errorM: null },
      { t: 1_500, nodeId: "b", rssiDb: null, snrDb: null, rangeM: 500, lat: null, lon: null, errorM: null },
    ]);
    expect(series?.nodes.map((node) => node.nodeId)).toEqual(["a", "b"]);
    expect(series?.nodes[0]?.rssi.map((point) => point.t)).toEqual([1_000, 2_000]);
    expect(series?.rssi).toEqual([-70, -60]);
    expect(series?.range).toEqual([300, 500]);
    expect([series?.t0, series?.t1]).toEqual([1_000, 2_000]);
    expect(historySeries([])).toBeNull();
  });
});

describe("candidats du catalogue", () => {
  test("classe par signature, bande et constructeur", () => {
    const entries = [
      { id: "elrs-24", nom: "ELRS", signature: "elrs", bandes: [{ basMHz: 2400, hautMHz: 2480 }] },
      { id: "dji-o4", nom: "DJI O4", constructeur: "DJI", signature: "dji", bandes: [{ basMHz: 5725, hautMHz: 5850 }] },
      { id: "dji-ocusync3", nom: "OcuSync 3", constructeur: "DJI", signature: "dji", bandes: [{ basMHz: 2400, hautMHz: 2483.5 }] },
    ] as unknown as CatalogueEntry[];
    expect(catalogueCandidates(track({ vendor: "DJI" }), entries).map((entry) => entry.id)).toEqual(["dji-ocusync3", "dji-o4"]);
    expect(catalogueCandidates(track({ signature: "unknown" }), entries)).toEqual([]);
  });
});
