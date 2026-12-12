import { describe, expect, test } from "bun:test";
import type { DroneRecord, NodeState, StateMessage, TrackState } from "../../src/shared/protocol.ts";
import { detectAlerts, emptyAlertMemory, overviewCounts } from "../../src/client/state/overview.ts";

const node = (patch: Partial<NodeState>): NodeState =>
  ({ nodeId: "n", name: "SDR Est", kind: "sdr", lat: 48.7, lon: 6.2, altM: null, headingDeg: null, pitchDeg: null, lastSeenMs: 100, rssiDb: null, mode: "scan", clockOffsetMs: null, ...patch }) as NodeState;

const track = (patch: Partial<TrackState>): TrackState => ({ trackId: "k-1", freqHz: 2_437_000_000, signature: "dji", confirmedBy: ["a", "b"], estimate: null, heatmap: null, status: "confirmed", ...patch });

const drone = (patch: Partial<DroneRecord>): DroneRecord => ({ droneId: "d-1", status: "actif", name: "Mavic", trackIds: [], ...patch }) as DroneRecord;

const state = (patch: Partial<StateMessage>): StateMessage => ({ type: "state", t: 1_000, nodes: [], tracks: [], ...patch });

describe("vue d'ensemble", () => {
  test("compte drones, confirmés, identifiés et postes", () => {
    const counts = overviewCounts(
      state({
        nodes: [node({ nodeId: "a" }), node({ nodeId: "b", online: false }), node({ nodeId: "u", kind: "ui" })],
        tracks: [track({}), track({ trackId: "k-2", status: "candidate", confirmedBy: [] }), track({ trackId: "k-3", status: "lost" })],
        drones: [drone({ model: "Mavic 3" }), drone({ droneId: "d-2" }), drone({ droneId: "d-3", status: "perdu", model: "Anafi" })],
      }),
    );
    expect(counts).toEqual({ active: 2, confirmed: 1, identified: 1, stationsOnline: 1, stationsTotal: 2 });
  });

  test("compte les pistes quand le registre manque", () => {
    expect(overviewCounts(state({ tracks: [track({ model: "Anafi" }), track({ trackId: "k-2" })] })).active).toBe(2);
    expect(overviewCounts(null).stationsTotal).toBe(0);
  });
});

describe("alertes", () => {
  test("se tait au premier état puis signale un nouveau drone une seule fois", () => {
    const memory = emptyAlertMemory();
    expect(detectAlerts(memory, state({ drones: [drone({})] }))).toEqual([]);
    const next = state({ drones: [drone({}), drone({ droneId: "d-2", name: "Anafi" })] });
    expect(detectAlerts(memory, next).map((alert) => alert.text)).toEqual(["Nouveau drone : Anafi"]);
    expect(detectAlerts(memory, next)).toEqual([]);
  });

  test("signale une piste qui s'approche d'un poste, avec hystérésis", () => {
    const memory = emptyAlertMemory();
    const station = node({ nodeId: "a", lat: 48.7, lon: 6.2 });
    const at = (dLat: number) => state({ nodes: [station], tracks: [track({ label: "DJI M3T", estimate: { lat: 48.7 + dLat, lon: 6.2, cep50M: 40, cep90M: 90 } })] });
    expect(detectAlerts(memory, at(0.01))).toEqual([]);
    const close = detectAlerts(memory, at(0.002));
    expect(close).toHaveLength(1);
    expect(close[0]?.kind).toBe("approche");
    expect(close[0]?.text).toContain("SDR Est");
    expect(detectAlerts(memory, at(0.0025))).toEqual([]);
    expect(detectAlerts(memory, at(0.01))).toEqual([]);
    expect(detectAlerts(memory, at(0.002))).toHaveLength(1);
  });
});
