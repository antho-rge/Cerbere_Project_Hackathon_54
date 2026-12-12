import { describe, expect, test } from "bun:test";
import type { AnnouncedDrone, TrackState } from "../../src/shared/protocol.ts";
import { aircraftText, announcedFeatures, flightText, gapText, linkAnnounced } from "../../src/client/map/announcedModel.ts";
import { isUnresolved, precisionOf, precisionText, trackTitle, UNRESOLVED_CEP90_M } from "../../src/client/map/trackPrecision.ts";

function track(patch: Partial<TrackState>): TrackState {
  return { trackId: "t1", freqHz: 2.44e9, signature: "dji", confirmedBy: ["a", "b"], estimate: { lat: 48.7, lon: 6.2, cep50M: 40, cep90M: 90 }, heatmap: null, status: "confirmed", ...patch };
}

function drone(patch: Partial<AnnouncedDrone>): AnnouncedDrone {
  return {
    uasId: "1581F5FJD239400CS0XY",
    transports: ["ble4"],
    mac: null,
    drone: { lat: 48.705, lon: 6.2, altM: 300, heightM: 48, speedMs: 6.2, trackDeg: 90 },
    pilot: { lat: 48.704, lon: 6.199, source: "live" },
    operatorId: null,
    selfId: null,
    seenBy: [],
    firstSeenT: 0,
    lastSeenMs: 500,
    trail: [],
    trackId: "t1",
    gapM: 560,
    isSuspect: true,
    ...patch,
  };
}

describe("positions annoncées", () => {
  test("relie l'annonce à la piste mesurée et trace l'écart", () => {
    const links = linkAnnounced([drone({})], [track({})]);
    expect(links[0]!.measured).toEqual({ lat: 48.7, lon: 6.2 });
    const roles = announcedFeatures(links).map((item) => [item.properties?.role, item.properties?.isSuspect]);
    expect(roles).toContainEqual(["pilote", undefined]);
    expect(roles).toContainEqual(["ecart", true]);
  });

  test("sans piste associée, pas de trait d'écart", () => {
    const links = linkAnnounced([drone({ trackId: null, gapM: null, isSuspect: false })], [track({})]);
    expect(links[0]!.measured).toBeNull();
    expect(announcedFeatures(links).some((item) => item.properties?.role === "ecart")).toBe(false);
    expect(gapText(links[0]!.drone)).toBe("pas de piste mesurée");
  });

  test("hauteur et vitesse lisibles", () => {
    expect(flightText(drone({}))).toBe("h 48 m  6,2 m/s");
    expect(flightText(drone({ drone: null }))).toBe("sans position");
    expect(gapText(drone({}))).toBe("écart 560 m");
  });
});

describe("précision d'une piste", () => {
  test("au-delà du seuil, position non résolue au lieu de hachures", () => {
    const wide = track({ estimate: { lat: 48.7, lon: 6.2, cep50M: 400, cep90M: UNRESOLVED_CEP90_M + 1 } });
    expect(isUnresolved(wide)).toBe(true);
    expect(precisionOf(wide)).toBe("non-resolue");
    expect(precisionText(wide)).toBe("position non résolue");
  });

  test("précise puis zone", () => {
    expect(precisionOf(track({}))).toBe("precise");
    expect(precisionOf(track({ estimate: { lat: 0, lon: 0, cep50M: 120, cep90M: 300 } }))).toBe("zone");
  });

  test("piste Wi-Fi titrée par son nom ou sa MAC", () => {
    expect(trackTitle(track({ source: "wifi-ap", label: "TELLO-5A21C3" }))).toBe("TELLO-5A21C3");
    expect(trackTitle(track({ source: "wifi-ap", mac: "60:60:1f:5a:21:c3" }))).toBe("Wi-Fi 60:60:1f:5a:21:c3");
    expect(trackTitle(track({}))).toContain("DJI");
  });
});

test("appareil annoncé : constructeur et modèle tirés des bases, rien sans eux", () => {
  expect(aircraftText(drone({ vendor: "DJI", model: "M3T" }))).toBe("DJI M3T");
  expect(aircraftText(drone({ vendor: "DJI", model: null }))).toBe("DJI");
  expect(aircraftText(drone({}))).toBeNull();
});
