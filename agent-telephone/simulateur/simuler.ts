import { parseArgs } from "node:util";

type Options = {
  server: string;
  phones: number;
  lat: number;
  lon: number;
  radiusM: number;
  durationS: number;
  wifiPeriodS: number;
  isQuiet: boolean;
};

type LatLon = { lat: number; lon: number };

type SimDrone = {
  uasId: string;
  mac: string;
  transport: "ble4" | "ble5lr" | "wifi-beacon";
  center: LatLon;
  orbitM: number;
  periodS: number;
  heightM: number;
  txDbm: number;
  pilot: LatLon;
  spoofNorthM: number;
};

type SimAccessPoint = { bssid: string; ssid: string; position: LatLon; freqMhz: number; txDbm: number; vendor: string; model: string; signature: string };

type Phone = {
  nodeId: string;
  name: string;
  socket: WebSocket;
  home: LatLon;
  isOpen: boolean;
  clockOffsetMs: number;
  amplitudeTask: { centerHz: number; spanHz: number; untilMs: number | null } | null;
  lastWifiScanMs: number;
};

type Tally = {
  sent: Record<string, number>;
  received: Record<string, number>;
  errors: Map<string, number>;
  tasks: string[];
  lastState: Record<string, unknown> | null;
};

const METERS_PER_DEG_LAT = 111_320;
const NOISE_FLOOR_DBM = -97;
const BLE_SENSITIVITY_DBM = -95;
const WIFI_SENSITIVITY_DBM = -90;
const BLE_CENTER_HZ = 2_440_000_000;
const BLE_SPAN_HZ = 80_000_000;
const CALLSIGNS = ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel"];

function readOptions(): Options {
  const { values } = parseArgs({
    options: {
      serveur: { type: "string", default: "ws://localhost:8780/ws" },
      telephones: { type: "string", default: "4" },
      lat: { type: "string", default: "48.7152" },
      lon: { type: "string", default: "6.2046" },
      rayon: { type: "string", default: "250" },
      duree: { type: "string", default: "30" },
      "periode-wifi": { type: "string", default: "30" },
      silencieux: { type: "boolean", default: false },
    },
  });
  return {
    server: values.serveur!,
    phones: Number(values.telephones),
    lat: Number(values.lat),
    lon: Number(values.lon),
    radiusM: Number(values.rayon),
    durationS: Number(values.duree),
    wifiPeriodS: Number(values["periode-wifi"]),
    isQuiet: values.silencieux!,
  };
}

function offset(origin: LatLon, northM: number, eastM: number): LatLon {
  return {
    lat: origin.lat + northM / METERS_PER_DEG_LAT,
    lon: origin.lon + eastM / (METERS_PER_DEG_LAT * Math.cos((origin.lat * Math.PI) / 180)),
  };
}

function distanceM(a: LatLon, b: LatLon): number {
  const northM = (b.lat - a.lat) * METERS_PER_DEG_LAT;
  const eastM = (b.lon - a.lon) * METERS_PER_DEG_LAT * Math.cos((a.lat * Math.PI) / 180);
  return Math.hypot(northM, eastM);
}

function gaussian(): number {
  return Math.sqrt(-2 * Math.log(1 - Math.random())) * Math.cos(2 * Math.PI * Math.random());
}

function receivedDbm(txDbm: number, distance: number, heightM: number): number {
  const slant = Math.max(1, Math.hypot(distance, heightM));
  return Math.round(txDbm - 40 - 10 * 2.2 * Math.log10(slant) + 4 * gaussian());
}

function droneAt(drone: SimDrone, tS: number): { position: LatLon; trackDeg: number; speedMs: number } {
  const angle = (2 * Math.PI * tS) / drone.periodS;
  const position = offset(drone.center, drone.orbitM * Math.cos(angle), drone.orbitM * Math.sin(angle));
  const trackDeg = (((angle * 180) / Math.PI + 90) % 360 + 360) % 360;
  return { position, trackDeg, speedMs: (2 * Math.PI * drone.orbitM) / drone.periodS };
}

function makeWorld(options: Options) {
  const center = { lat: options.lat, lon: options.lon };
  const drones: SimDrone[] = [
    { uasId: "SIM54BLE000000000001", mac: "60:60:1f:aa:00:01", transport: "ble4", center: offset(center, 80, -60), orbitM: 120, periodS: 60, heightM: 60, txDbm: 4, pilot: offset(center, -40, -150), spoofNorthM: 0 },
    { uasId: "SIM54WIFI00000000002", mac: "60:60:1f:aa:00:02", transport: "wifi-beacon", center: offset(center, -120, 150), orbitM: 60, periodS: 45, heightM: 40, txDbm: 18, pilot: offset(center, -200, 200), spoofNorthM: 0 },
    { uasId: "SIM54LR0000000000003", mac: "60:60:1f:aa:00:03", transport: "ble5lr", center: offset(center, 200, 220), orbitM: 40, periodS: 50, heightM: 80, txDbm: 8, pilot: offset(center, 260, 300), spoofNorthM: 700 },
  ];
  const accessPoints: SimAccessPoint[] = [
    { bssid: "60:60:1f:12:34:56", ssid: "TELLO-5A1B2C", position: offset(center, 30, 90), freqMhz: 2437, txDbm: 15, vendor: "Ryze/DJI", model: "Tello", signature: "wifi" },
  ];
  return { drones, accessPoints };
}

function hello(phone: Phone) {
  return {
    type: "hello",
    nodeId: phone.nodeId,
    name: phone.name,
    kind: "phone",
    agentClass: "phone-wifi",
    caps: {
      sdr: "none",
      iq: false,
      calDbm: 0,
      remoteId: true,
      radios: ["wifi", "ble"],
      bleLongRange: true,
      wifiAware: false,
      wifiInformationElements: true,
      app: "agent-telephone simulateur",
    },
  };
}

function snr(rssi: number): number {
  return Math.round((rssi - NOISE_FLOOR_DBM) * 10) / 10;
}

function remoteIdDetection(phone: Phone, t: number, drone: SimDrone, rssi: number, freqHz: number, bwHz: number) {
  const isWifi = drone.transport === "wifi-beacon";
  return {
    type: "detection",
    nodeId: phone.nodeId,
    t,
    freqHz,
    bwHz,
    rssiDb: rssi,
    snrDb: snr(rssi),
    signature: isWifi ? "wifi" : "unknown",
    confidence: 0.99,
    source: "remoteid",
    transport: drone.transport,
    mac: drone.mac,
    uasId: drone.uasId,
  };
}

function remoteIdMessage(phone: Phone, t: number, drone: SimDrone, rssi: number, tS: number) {
  const { position, trackDeg, speedMs } = droneAt(drone, tS);
  const announced = offset(position, drone.spoofNorthM, 0);
  return {
    type: "remoteid",
    nodeId: phone.nodeId,
    t,
    transport: drone.transport,
    mac: drone.mac,
    rssiDb: rssi,
    uasId: drone.uasId,
    idType: "serial",
    uaType: 2,
    drone: {
      lat: announced.lat,
      lon: announced.lon,
      altGeoM: 250 + drone.heightM,
      altBaroM: 240 + drone.heightM,
      heightM: drone.heightM,
      heightRef: "takeoff",
      speedMs: Math.round(speedMs * 4) / 4,
      vSpeedMs: 0,
      trackDeg: Math.round(trackDeg),
      status: 2,
      tsS: Math.round(((Date.now() / 1000) % 3600) * 10) / 10,
    },
    pilot: { lat: drone.pilot.lat, lon: drone.pilot.lon, altGeoM: 250, source: "live" },
    operatorId: "FRAsimulateur0054",
    selfId: "Simulation agent-telephone",
    eu: { category: 1, class: 2 },
  };
}

function accessPointDetection(phone: Phone, t: number, ap: SimAccessPoint, rssi: number) {
  return {
    type: "detection",
    nodeId: phone.nodeId,
    t,
    freqHz: ap.freqMhz * 1_000_000,
    bwHz: 20_000_000,
    rssiDb: rssi,
    snrDb: snr(rssi),
    signature: ap.signature,
    confidence: 0.95,
    source: "wifi-ap",
    mac: ap.bssid,
    ssid: ap.ssid,
    vendor: ap.vendor,
    model: ap.model,
    reason: `SSID ${ap.ssid}`,
  };
}

function amplitude(phone: Phone, t: number, freqHz: number, bwHz: number, rssi: number) {
  const task = phone.amplitudeTask;
  if (!task) return null;
  if (task.untilMs !== null && t > task.untilMs) {
    phone.amplitudeTask = null;
    return null;
  }
  if (Math.abs(freqHz - task.centerHz) > Math.max(task.spanHz, bwHz) / 2) return null;
  return { type: "amplitude", nodeId: phone.nodeId, t0: t, dtMs: 1000, freqHz, bwHz, samplesDb: [rssi], noiseFloorDb: NOISE_FLOOR_DBM };
}

function connectPhone(index: number, options: Options, tally: Tally): Phone {
  const angle = (2 * Math.PI * index) / options.phones;
  const home = offset({ lat: options.lat, lon: options.lon }, options.radiusM * Math.cos(angle), options.radiusM * Math.sin(angle));
  const socket = new WebSocket(options.server);
  const phone: Phone = {
    nodeId: `t-sim${index + 1}`,
    name: `${CALLSIGNS[index % CALLSIGNS.length]} (sim)`,
    socket,
    home,
    isOpen: false,
    clockOffsetMs: 0,
    amplitudeTask: null,
    lastWifiScanMs: -Infinity,
  };
  socket.addEventListener("open", () => {
    phone.isOpen = true;
    send(phone, hello(phone), tally);
    send(phone, { type: "ping", t0: Date.now() }, tally);
  });
  socket.addEventListener("message", (event) => receive(phone, String(event.data), tally, options));
  socket.addEventListener("close", () => {
    phone.isOpen = false;
  });
  socket.addEventListener("error", () => {
    tally.errors.set(`connexion impossible à ${options.server}`, (tally.errors.get(`connexion impossible à ${options.server}`) ?? 0) + 1);
  });
  return phone;
}

function send(phone: Phone, message: Record<string, unknown> | null, tally: Tally): void {
  if (!message || !phone.isOpen) return;
  phone.socket.send(JSON.stringify(message));
  const type = String(message.type);
  tally.sent[type] = (tally.sent[type] ?? 0) + 1;
}

function receive(phone: Phone, raw: string, tally: Tally, options: Options): void {
  const message = JSON.parse(raw) as Record<string, unknown>;
  const type = String(message.type);
  tally.received[type] = (tally.received[type] ?? 0) + 1;
  if (type === "pong") {
    const now = Date.now();
    const t0 = Number(message.t0);
    const t1 = Number(message.t1);
    const t2 = Number(message.t2);
    phone.clockOffsetMs = ((t1 - t0) + (t2 - now)) / 2;
    send(phone, { type: "clock", nodeId: phone.nodeId, offsetMs: phone.clockOffsetMs, delayMs: now - t0 - (t2 - t1) }, tally);
  } else if (type === "task") {
    const durationMs = Number(message.durationMs ?? 0);
    phone.amplitudeTask = message.mode === "amplitude"
      ? { centerHz: Number(message.centerHz), spanHz: Number(message.spanHz), untilMs: durationMs > 0 ? Date.now() + durationMs : null }
      : null;
    tally.tasks.push(`${phone.nodeId} ${String(message.mode)} ${Math.round(Number(message.centerHz) / 1e6)} MHz`);
  } else if (type === "error") {
    const reason = String(message.reason);
    tally.errors.set(reason, (tally.errors.get(reason) ?? 0) + 1);
    if (!options.isQuiet && (tally.errors.get(reason) ?? 0) === 1) console.log(`  erreur serveur pour ${phone.nodeId} : ${reason}`);
  } else if (type === "state") {
    tally.lastState = message;
  }
}

function phonePosition(phone: Phone, tS: number): LatLon {
  return offset(phone.home, 15 * Math.sin(tS / 20), 15 * Math.cos(tS / 25));
}

function tickPhone(phone: Phone, world: ReturnType<typeof makeWorld>, tS: number, options: Options, tally: Tally): void {
  const t = Math.round(Date.now() + phone.clockOffsetMs);
  const position = phonePosition(phone, tS);
  send(phone, { type: "pose", nodeId: phone.nodeId, t, lat: position.lat, lon: position.lon, altM: 250, accM: 4 + Math.random() * 3, headingDeg: (tS * 7) % 360, pitchDeg: -5, rollDeg: 0, headingAccDeg: 12 }, tally);
  for (const drone of world.drones) {
    if (drone.transport === "wifi-beacon") continue;
    const { position: dronePosition } = droneAt(drone, tS);
    const rssi = receivedDbm(drone.txDbm, distanceM(position, dronePosition), drone.heightM);
    if (rssi < BLE_SENSITIVITY_DBM) continue;
    send(phone, remoteIdDetection(phone, t, drone, rssi, BLE_CENTER_HZ, BLE_SPAN_HZ), tally);
    send(phone, amplitude(phone, t, BLE_CENTER_HZ, BLE_SPAN_HZ, rssi), tally);
    send(phone, remoteIdMessage(phone, t, drone, rssi, tS), tally);
  }
  if (Date.now() - phone.lastWifiScanMs < options.wifiPeriodS * 1000) return;
  phone.lastWifiScanMs = Date.now();
  for (const drone of world.drones.filter((candidate) => candidate.transport === "wifi-beacon")) {
    const { position: dronePosition } = droneAt(drone, tS);
    const rssi = receivedDbm(drone.txDbm, distanceM(position, dronePosition), drone.heightM);
    if (rssi < WIFI_SENSITIVITY_DBM) continue;
    send(phone, remoteIdDetection(phone, t, drone, rssi, 2_437_000_000, 20_000_000), tally);
    send(phone, amplitude(phone, t, 2_437_000_000, 20_000_000, rssi), tally);
    send(phone, remoteIdMessage(phone, t, drone, rssi, tS), tally);
  }
  for (const ap of world.accessPoints) {
    const rssi = receivedDbm(ap.txDbm, distanceM(position, ap.position), 1.5);
    if (rssi < WIFI_SENSITIVITY_DBM) continue;
    send(phone, accessPointDetection(phone, t, ap, rssi), tally);
    send(phone, amplitude(phone, t, ap.freqMhz * 1_000_000, 20_000_000, rssi), tally);
  }
}

function summarizeState(state: Record<string, unknown> | null, phoneIds: Set<string>): string[] {
  if (!state) return ["aucun état reçu (normal si le serveur n'envoie pas state aux téléphones)"];
  const nodes = (state.nodes as Record<string, unknown>[] | undefined) ?? [];
  const ours = nodes.filter((node) => phoneIds.has(String(node.nodeId)));
  const tracks = (state.tracks as Record<string, unknown>[] | undefined) ?? [];
  const announced = (state.announced as Record<string, unknown>[] | undefined) ?? [];
  const lines = [
    `nœuds simulés vus dans state : ${ours.length}/${phoneIds.size} (${ours.map((node) => `${String(node.nodeId)} classe=${String(node.agentClass ?? "?")} en ligne=${String(node.online ?? "?")}`).join(", ")})`,
    `pistes : ${tracks.length} (${tracks.map((track) => `${String(track.trackId)} ${String(track.source ?? track.signature)} ${String(track.label ?? track.mac ?? "")} ${String(track.status ?? "")}`).join(" ; ")})`,
    `drones annoncés : ${announced.length} (${announced.map((drone) => `${String(drone.uasId)} vu par ${((drone.seenBy as unknown[]) ?? []).length} suspect=${String(drone.isSuspect)}`).join(" ; ")})`,
  ];
  return lines;
}

async function main(): Promise<void> {
  const options = readOptions();
  const world = makeWorld(options);
  const tally: Tally = { sent: {}, received: {}, errors: new Map(), tasks: [], lastState: null };
  console.log(`Simulation de ${options.phones} téléphones phone-wifi autour de ${options.lat}, ${options.lon} (rayon ${options.radiusM} m) vers ${options.server}, ${options.durationS} s`);
  const phones = Array.from({ length: options.phones }, (_, index) => connectPhone(index, options, tally));
  const startedAt = Date.now();
  let second = 0;
  await new Promise<void>((resolve) => {
    const timer = setInterval(() => {
      const tS = (Date.now() - startedAt) / 1000;
      second += 1;
      for (const phone of phones) tickPhone(phone, world, tS, options, tally);
      if (second % 10 === 0 && phones[0]?.isOpen) phones.forEach((phone) => send(phone, { type: "ping", t0: Date.now() }, tally));
      if (!options.isQuiet && second % 5 === 0) console.log(`  t=${Math.round(tS)} s envoyés ${JSON.stringify(tally.sent)}`);
      if (tS >= options.durationS) {
        clearInterval(timer);
        resolve();
      }
    }, 1000);
  });
  phones.forEach((phone) => phone.socket.close());
  console.log("Bilan");
  console.log(`  envoyés : ${JSON.stringify(tally.sent)}`);
  console.log(`  reçus : ${JSON.stringify(tally.received)}`);
  console.log(`  tâches reçues : ${tally.tasks.length}${tally.tasks.length ? ` (dernière : ${tally.tasks.at(-1)})` : ""}`);
  console.log(`  erreurs serveur : ${tally.errors.size === 0 ? "aucune" : [...tally.errors].map(([reason, count]) => `${reason} ×${count}`).join(" ; ")}`);
  for (const line of summarizeState(tally.lastState, new Set(phones.map((phone) => phone.nodeId)))) console.log(`  ${line}`);
  const isConnected = (tally.received.welcome ?? 0) > 0 || (tally.received.pong ?? 0) > 0;
  process.exit(isConnected ? 0 : 1);
}

await main();
