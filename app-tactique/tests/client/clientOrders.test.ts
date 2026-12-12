import { describe, expect, test } from "bun:test";
import type { DroneRecord, NodeState, OrderKind, OrderProgress, OrderState, TrackState } from "../../src/shared/protocol.ts";
import {
  capableAgents,
  eligibility,
  fromFieldValue,
  isOrderOpen,
  missingFields,
  orderPhase,
  orderProgress,
  runningOrderFor,
  suggestedOrder,
  suggestedParams,
  toFieldValue,
} from "../../src/client/state/orderModel.ts";

const track58: TrackState = { trackId: "k-2", freqHz: 5_785_000_000, signature: "dji", confirmedBy: [], estimate: null, heatmap: null };
const wifiTrack: TrackState = { trackId: "m-1", freqHz: 2_437_000_000, signature: "wifi", confirmedBy: [], estimate: null, heatmap: null, mac: "60:60:1f:5a:21:c3" };

const tello: DroneRecord = {
  droneId: "d-1",
  firstSeenT: 0,
  lastSeenT: 0,
  status: "actif",
  name: "Tello",
  protocolId: "ryze-tello",
  confidence: 0.6,
  identifiers: { uasId: null, mac: "60:60:1f:5a:21:c3", ssid: "TELLO-5A21C3" },
  sources: ["wifi-ap"],
  seenBy: [],
  trackIds: ["m-1"],
  announcedId: null,
  position: null,
  pilot: null,
  isSuspect: false,
  weaknessCount: 3,
  bandHz: 2_437_000_000,
};

function node(nodeId: string, orders: OrderKind[] | undefined, patch: Partial<NodeState> = {}): NodeState {
  return {
    nodeId,
    name: nodeId,
    kind: "sdr",
    lat: null,
    lon: null,
    altM: null,
    headingDeg: null,
    pitchDeg: null,
    lastSeenMs: 100,
    rssiDb: null,
    mode: "scan",
    clockOffsetMs: null,
    online: true,
    caps: orders ? { orders } : {},
    ...patch,
  };
}

describe("valeurs proposées d'un ordre", () => {
  test("surveiller la bande de la piste choisie", () => {
    expect(suggestedParams("watchBand", { drone: null, track: track58 })).toEqual({ lowHz: 5_725_000_000, highHz: 5_875_000_000, durationMs: 60_000 });
  });

  test("sans contexte, la bande 2,4 GHz par défaut", () => {
    expect(suggestedParams("watchBand", { drone: null, track: null })).toMatchObject({ lowHz: 2_400_000_000, highHz: 2_483_500_000 });
  });

  test("fréquence de la piste pour le canal, l'I/Q et le DroneID", () => {
    expect(suggestedParams("lockChannel", { drone: null, track: track58 })).toEqual({ freqHz: 5_785_000_000, durationMs: 30_000 });
    expect(suggestedParams("captureIq", { drone: null, track: track58 })).toEqual({ centerHz: 5_785_000_000, rateHz: 20_000_000, durationMs: 500 });
    expect(suggestedParams("decodeDroneId", { drone: null, track: track58 })).toEqual({ centerHz: 5_785_000_000 });
  });

  test("adresse MAC du drone et piste du drone", () => {
    expect(suggestedParams("followMac", { drone: tello, track: null })).toEqual({ mac: "60:60:1f:5a:21:c3", durationMs: 60_000 });
    expect(suggestedParams("identify", { drone: tello, track: null })).toEqual({ trackId: "m-1" });
    expect(suggestedParams("bearingSweep", { drone: null, track: null })).toEqual({});
  });

  test("ordre proposé selon le contexte", () => {
    expect(suggestedOrder({ drone: tello, track: wifiTrack })).toBe("followMac");
    expect(suggestedOrder({ drone: null, track: track58 })).toBe("lockChannel");
    expect(suggestedOrder({ drone: null, track: null })).toBe("watchBand");
  });

  test("champs manquants", () => {
    expect(missingFields("followMac", { durationMs: 1000 }).map((field) => field.key)).toEqual(["mac"]);
    expect(missingFields("watchBand", suggestedParams("watchBand", { drone: null, track: null }))).toEqual([]);
  });

  test("conversion des champs du formulaire", () => {
    expect(toFieldValue("MHz", 2_437_000_000)).toBe("2437");
    expect(fromFieldValue("MHz", "2437,5")).toBe(2_437_500_000);
    expect(toFieldValue("s", 60_000)).toBe("60");
    expect(fromFieldValue("s", "1.5")).toBe(1500);
    expect(fromFieldValue("Méch/s", "20")).toBe(20_000_000);
    expect(fromFieldValue("MHz", "abc")).toBeUndefined();
    expect(fromFieldValue("texte", "  aa:bb  ")).toBe("aa:bb");
  });
});

describe("agents capables", () => {
  const sdr = node("sdr-1", ["captureIq", "lockChannel"]);
  const phone = node("tel-1", ["followMac"], { kind: "phone" });
  const silent = node("pc-1", undefined);
  const offline = node("sdr-2", ["captureIq"], { online: false });
  const screen = node("u-1", ["captureIq"], { kind: "ui" });

  test("seuls les agents qui annoncent l'ordre et sont en ligne", () => {
    expect(capableAgents([sdr, phone, silent, offline, screen], "captureIq").map((item) => item.nodeId)).toEqual(["sdr-1"]);
  });

  test("raison donnée pour un agent non capable", () => {
    expect(eligibility(phone, "captureIq")).toEqual({ isCapable: false, reason: "ne sait pas faire cet ordre" });
    expect(eligibility(silent, "captureIq").reason).toBe("n'annonce aucun ordre");
    expect(eligibility(offline, "captureIq").reason).toBe("hors ligne");
  });
});

function progress(nodeId: string, status: OrderProgress["status"], value: number | null = null): OrderProgress {
  return { nodeId, status, progress: value, result: null, reason: null, updatedT: 0 };
}

function order(perNode: OrderProgress[]): OrderState {
  return { orderId: "o-1", order: "captureIq", params: {}, issuedBy: null, issuedT: 0, perNode };
}

describe("état agrégé d'un ordre", () => {
  test("phases", () => {
    expect(orderPhase(order([]))).toBe("envoye");
    expect(orderPhase(order([progress("a", "sent"), progress("b", "accepted")]))).toBe("accepte");
    expect(orderPhase(order([progress("a", "running"), progress("b", "done")]))).toBe("en-cours");
    expect(orderPhase(order([progress("a", "done"), progress("b", "done")]))).toBe("termine");
    expect(orderPhase(order([progress("a", "done"), progress("b", "refused")]))).toBe("partiel");
    expect(orderPhase(order([progress("a", "failed"), progress("b", "refused")]))).toBe("echoue");
    expect(orderPhase(order([progress("a", "refused")]))).toBe("refuse");
  });

  test("ouvert tant qu'un agent n'a pas fini", () => {
    expect(isOrderOpen(order([progress("a", "running"), progress("b", "done")]))).toBe(true);
    expect(isOrderOpen(order([progress("a", "done")]))).toBe(false);
    expect(isOrderOpen(order([]))).toBe(true);
  });

  test("progression moyenne, un agent fini compte pour un", () => {
    expect(orderProgress(order([progress("a", "running", 0.5), progress("b", "done")]))).toBeCloseTo(0.75);
    expect(orderProgress(order([]))).toBe(0);
  });

  test("ordre en cours d'un agent", () => {
    const running = order([progress("a", "running", 0.2)]);
    expect(runningOrderFor([order([progress("a", "done")]), running], "a")).toBe(running);
    expect(runningOrderFor([running], "b")).toBeNull();
  });
});
