import type { AnnouncedDrone, NodeState, StateMessage, TrackState } from "../../shared/protocol.ts";

type Point = { lat: number; lon: number };

function offset(point: Point, northM: number, eastM: number): Point {
  return { lat: point.lat + northM / 111_320, lon: point.lon + eastM / (111_320 * Math.cos((point.lat * Math.PI) / 180)) };
}

function fieldNode(base: Point, nodeId: string, name: string, agentClass: NodeState["agentClass"], northM: number, eastM: number): NodeState {
  const at = offset(base, northM, eastM);
  const isPhone = agentClass === "phone-wifi";
  return {
    nodeId,
    name,
    kind: isPhone ? "phone" : "sdr",
    lat: at.lat,
    lon: at.lon,
    altM: 380,
    headingDeg: null,
    pitchDeg: null,
    lastSeenMs: 800,
    rssiDb: -68,
    mode: "scan",
    clockOffsetMs: 4,
    accM: 5,
    online: true,
    agentClass,
    caps: { radios: isPhone ? ["wifi", "ble"] : ["wifi-monitor", "ble"], remoteId: true },
  };
}

function announced(uasId: string, drone: Point, pilot: Point, trackId: string | null, gapM: number | null, isSuspect: boolean, seenBy: string): AnnouncedDrone {
  return {
    uasId,
    transports: ["ble4"],
    mac: null,
    drone: { lat: drone.lat, lon: drone.lon, altM: 432, heightM: 48, speedMs: 6.2, trackDeg: 132 },
    pilot: { lat: pilot.lat, lon: pilot.lon, source: "live" },
    operatorId: "FRA-OP-1234",
    selfId: null,
    seenBy: [{ nodeId: seenBy, rssiDb: -71, ageMs: 900 }],
    firstSeenT: Date.now() - 60_000,
    lastSeenMs: 900,
    trail: [0, 1, 2, 3, 4].map((step) => {
      const point = offset(drone, -step * 25, step * 20);
      return [point.lon, point.lat] as [number, number];
    }),
    trackId,
    gapM,
    isSuspect,
    isSimulated: true,
  };
}

export function enrichState(state: StateMessage): StateMessage {
  const anchor = state.tracks.find((track) => track.estimate)?.estimate ?? (state.sim ? { lat: state.sim.centerLat, lon: state.sim.centerLon } : null);
  if (!anchor) return state;
  const center = state.sim ? { lat: state.sim.centerLat, lon: state.sim.centerLon } : anchor;
  const measured = state.tracks.find((track) => track.estimate) ?? null;
  const nodes = [
    ...state.nodes.filter((node) => !node.nodeId.startsWith("demo-")),
    fieldNode(center, "demo-tel", "Golf", "phone-wifi", -180, 120),
    fieldNode(center, "demo-pc", "Hotel", "pc-wifi", 160, -60),
  ];
  const wifiAnchor = offset(center, -120, 260);
  const wifiTrack: TrackState = {
    trackId: "demo-wifi",
    freqHz: 2.437e9,
    signature: "wifi",
    confirmedBy: ["demo-tel", "demo-pc"],
    detectedBy: ["demo-tel"],
    estimate: { lat: wifiAnchor.lat, lon: wifiAnchor.lon, cep50M: 45, cep90M: 110 },
    heatmap: null,
    status: "confirmed",
    source: "wifi-ap",
    mac: "60:60:1f:5a:21:c3",
    label: "TELLO-5A21C3",
    uasId: null,
  };
  const farAnchor = offset(center, 420, 520);
  const unresolvedTrack: TrackState = {
    trackId: "demo-flou",
    freqHz: 5.785e9,
    signature: "dji",
    confirmedBy: ["demo-pc"],
    estimate: { lat: farAnchor.lat, lon: farAnchor.lon, cep50M: 520, cep90M: 1400 },
    heatmap: null,
    status: "candidate",
    source: "sdr",
  };
  const spoofedDrone = measured?.estimate ? offset(measured.estimate, 620, 180) : offset(center, 300, -300);
  const honestDrone = offset(wifiAnchor, 30, 25);
  const drones = [
    announced("1581F5FJD239400CS0XY", spoofedDrone, offset(spoofedDrone, -260, -340), measured?.trackId ?? null, measured ? 646 : null, Boolean(measured), "demo-tel"),
    announced("TEST54HACKATHON00001", honestDrone, offset(honestDrone, -150, 120), "demo-wifi", 39, false, "demo-pc"),
  ];
  return {
    ...state,
    nodes,
    tracks: [...state.tracks.filter((track) => !track.trackId.startsWith("demo-")), wifiTrack, unresolvedTrack],
    announced: [...(state.announced ?? []), ...drones],
  };
}
