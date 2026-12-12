import type { DroneRecord, NodeState, OrderKind, OrderState, StateMessage, TrackState } from "../../shared/protocol.ts";
import { classOf, type FieldClass } from "../state/agentClasses.ts";

const STARTED_AT = Date.now();
const MINUTE = 60_000;

const ORDERS_BY_CLASS: Record<FieldClass, OrderKind[]> = {
  "sdr-wide": ["watchBand", "lockChannel", "captureIq", "bearingSweep", "identify", "decodeDroneId"],
  "pc-wifi": ["watchBand", "followMac", "identify"],
  "phone-wifi": ["followMac"],
  "sdr-narrow": ["lockChannel"],
};

const WEAKNESSES: Record<string, number> = { "dji-ocusync3": 1, "dji-droneid": 3, "ryze-tello": 4, "parrot-anafi": 2, "elrs-24": 1, "remoteid-ble4": 2, "wifi-jouet": 3 };

function protocolOf(track: TrackState): { protocolId: string; name: string } {
  if (track.signature === "dji") return { protocolId: "dji-ocusync3", name: "DJI Mini 3 Pro" };
  if (track.signature === "elrs") return { protocolId: "elrs-24", name: "Radiocommande ELRS" };
  if (track.label?.startsWith("TELLO")) return { protocolId: "ryze-tello", name: "Ryze Tello" };
  if (track.signature === "wifi") return { protocolId: "parrot-anafi", name: track.label ?? "Parrot Anafi" };
  return { protocolId: "wifi-jouet", name: "Drone inconnu" };
}

function withOrders(node: NodeState): NodeState {
  if (node.caps?.orders) return node;
  const agentClass = classOf(node);
  if (!agentClass || agentClass === "ui") return node;
  return { ...node, caps: { ...node.caps, orders: ORDERS_BY_CLASS[agentClass] } };
}

function trackDrone(track: TrackState, index: number, state: StateMessage): DroneRecord {
  const { protocolId, name } = protocolOf(track);
  const announced = (state.announced ?? []).find((item) => item.trackId === track.trackId || (track.uasId && item.uasId === track.uasId));
  const estimate = track.estimate;
  const firstSeenT = track.firstSeenT ?? STARTED_AT - (index + 2) * 3 * MINUTE;
  return {
    droneId: `demo-d${index + 1}`,
    firstSeenT,
    lastSeenT: state.t - (index % 3) * 1200,
    status: "actif",
    name: announced ? `${name} (Remote ID)` : name,
    protocolId,
    confidence: track.status === "confirmed" ? 0.8 : 0.45,
    identifiers: { uasId: announced?.uasId ?? track.uasId ?? null, mac: track.mac ?? announced?.mac ?? null, ssid: track.label ?? null },
    sources: [...new Set([track.source ?? "sdr", ...(announced ? (["remoteid"] as const) : [])])],
    seenBy: [...new Set([...track.confirmedBy, ...(track.detectedBy ?? [])])],
    trackIds: [track.trackId],
    announcedId: announced?.uasId ?? null,
    position: estimate ? { lat: estimate.lat, lon: estimate.lon, kind: "mesurée", cepM: Math.round(estimate.cep50M) } : null,
    pilot: announced?.pilot ? { lat: announced.pilot.lat, lon: announced.pilot.lon } : null,
    isSuspect: announced?.isSuspect ?? false,
    weaknessCount: WEAKNESSES[protocolId] ?? 0,
    bandHz: track.freqHz,
    isSimulated: true,
  };
}

function historicalDrones(state: StateMessage): DroneRecord[] {
  const anchor = state.sim ? { lat: state.sim.centerLat, lon: state.sim.centerLon } : null;
  const base = {
    status: "perdu" as const,
    confidence: 0.6,
    seenBy: state.nodes.slice(0, 2).map((node) => node.nodeId),
    trackIds: [],
    announcedId: null,
    pilot: null,
    isSuspect: false,
    isSimulated: true,
  };
  return [
    {
      ...base,
      droneId: "demo-h1",
      firstSeenT: STARTED_AT - 42 * MINUTE,
      lastSeenT: STARTED_AT - 31 * MINUTE,
      name: "Parrot Bebop 2",
      protocolId: "parrot-bebop",
      identifiers: { uasId: null, mac: "90:3a:e6:11:4c:02", ssid: "Bebop2-114C02" },
      sources: ["wifi-ap"],
      position: anchor ? { lat: anchor.lat + 0.002, lon: anchor.lon - 0.003, kind: "mesurée", cepM: 80 } : null,
      weaknessCount: 3,
      bandHz: 2.462e9,
    },
    {
      ...base,
      droneId: "demo-h2",
      firstSeenT: STARTED_AT - 25 * MINUTE,
      lastSeenT: STARTED_AT - 18 * MINUTE,
      name: "Inconnu 5,8 GHz",
      protocolId: null,
      identifiers: { uasId: null, mac: null, ssid: null },
      sources: ["sdr"],
      position: null,
      weaknessCount: 0,
      bandHz: 5.8e9,
    },
  ];
}

function demoOrders(state: StateMessage, nodes: NodeState[]): OrderState[] {
  const byClass = (agentClass: FieldClass) => nodes.find((node) => classOf(node) === agentClass)?.nodeId ?? null;
  const sdr = byClass("sdr-wide");
  const wifi = byClass("pc-wifi");
  const phone = byClass("phone-wifi");
  const track = state.tracks.find((item) => item.estimate);
  const cycle = ((state.t - STARTED_AT) % 40_000) / 40_000;
  const orders: OrderState[] = [];
  if (sdr) {
    orders.push({
      orderId: "demo-o3",
      order: "captureIq",
      params: { centerHz: track?.freqHz ?? 2.437e9, rateHz: 20_000_000, durationMs: 500 },
      issuedBy: "u-demo",
      issuedT: state.t - 12_000,
      perNode: [{ nodeId: sdr, status: "running", progress: cycle, result: null, reason: null, updatedT: state.t }],
    });
  }
  if (wifi) {
    orders.push({
      orderId: "demo-o2",
      order: "followMac",
      params: { mac: "60:60:1f:5a:21:c3", durationMs: 60_000 },
      issuedBy: "u-demo",
      issuedT: STARTED_AT - 4 * MINUTE,
      perNode: [{ nodeId: wifi, status: "done", progress: 1, result: { trames: 214, rssiMoyenDbm: -61, canal: 6 }, reason: null, updatedT: STARTED_AT - 3 * MINUTE }],
    });
  }
  if (phone && sdr) {
    orders.push({
      orderId: "demo-o1",
      order: "bearingSweep",
      params: { trackId: track?.trackId ?? "k-1" },
      issuedBy: "u-demo",
      issuedT: STARTED_AT - 9 * MINUTE,
      perNode: [
        { nodeId: sdr, status: "done", progress: 1, result: { azimutDeg: 132, ecartTypeDeg: 9 }, reason: null, updatedT: STARTED_AT - 8 * MINUTE },
        { nodeId: phone, status: "refused", progress: null, result: null, reason: "pas d'antenne directive", updatedT: STARTED_AT - 9 * MINUTE },
      ],
    });
  }
  return orders;
}

export function enrichRegistry(state: StateMessage): StateMessage {
  const nodes = state.nodes.map(withOrders);
  const active = state.tracks.filter((track) => track.status !== "lost");
  const drones = state.drones?.length ? state.drones : [...active.map((track, index) => trackDrone(track, index, state)), ...historicalDrones(state)].sort((a, b) => b.lastSeenT - a.lastSeenT);
  return { ...state, nodes, drones, orders: state.orders?.length ? state.orders : demoOrders(state, nodes) };
}
