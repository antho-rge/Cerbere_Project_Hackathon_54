import { spawn, execFile } from "node:child_process";
import { parseArgs } from "node:util";

const NOISE_FLOOR_DBM = -97;
const DETECTION_PERIOD_MS = 1000;

const SSID_PATTERNS = [
  [/^RID-[0-9A-Z]{8,20}$/, "inconnu", "Remote ID (SSID RID-<série>)", 0.9, "wifi"],
  [/^TELLO-[0-9A-F]{6}$/i, "Ryze/DJI", "Tello", 0.95, "wifi"],
  [/^ANAFI/i, "Parrot", "Anafi", 0.9, "wifi"],
  [/^(Bebop|BebopDrone|Disco|SkyController)/i, "Parrot", "Bebop/Disco", 0.9, "wifi"],
  [/^(Spark|Mavic ?Air|MavicAir|Mini ?SE|TELLO|Phantom|PHANTOM)[-_ ]/i, "DJI", "DJI Wi-Fi", 0.85, "dji"],
  [/^(DJI|dji)[-_ ]/, "DJI", "DJI", 0.7, "dji"],
  [/(drone|fpv|uav|quadcopter|wifi[-_ ]?uav)/i, "générique", "drone jouet Wi-Fi", 0.5, "wifi"],
];

const OUI_VENDORS = {
  "90:03:b7": ["Parrot", "wifi"],
  "a0:14:3d": ["Parrot", "wifi"],
  "00:12:1c": ["Parrot", "wifi"],
  "00:26:7e": ["Parrot", "wifi"],
  "60:60:1f": ["DJI", "dji"],
  "34:d2:62": ["DJI", "dji"],
  "48:1c:b9": ["DJI", "dji"],
};

function readOptions() {
  const { values } = parseArgs({
    options: {
      serveur: { type: "string" },
      nom: { type: "string", default: "Termux" },
      noeud: { type: "string", default: `t-tx${Math.random().toString(16).slice(2, 6)}` },
      periode: { type: "string", default: "10" },
      tous: { type: "boolean", default: false },
      duree: { type: "string", default: "0" },
    },
  });
  if (!values.serveur) {
    console.error("usage : node agent-termux.mjs --serveur ws://192.168.1.20:8780/ws [--nom Alpha] [--periode 10] [--tous]");
    process.exit(2);
  }
  return {
    server: values.serveur,
    name: values.nom,
    nodeId: values.noeud,
    periodMs: Number(values.periode) * 1000,
    isSendingAll: values.tous,
    durationMs: Number(values.duree) * 1000,
  };
}

export function classifyAccessPoint(ssid, bssid) {
  const oui = (bssid ?? "").toLowerCase().slice(0, 8);
  const byOui = OUI_VENDORS[oui];
  if (ssid) {
    for (const [pattern, vendor, model, confidence, signature] of SSID_PATTERNS) {
      if (pattern.test(ssid)) return { vendor, model, reason: `SSID ${ssid}`, confidence: Math.min(0.99, confidence + (byOui ? 0.05 : 0)), signature };
    }
  }
  if (byOui) return { vendor: byOui[0], model: "inconnu", reason: `OUI ${oui}`, confidence: 0.6, signature: byOui[1] };
  return null;
}

function commandFor(envName, fallback) {
  const override = process.env[envName];
  return override ? ["sh", ["-c", override]] : fallback;
}

function runJson(envName, fallback) {
  const [command, args] = commandFor(envName, fallback);
  return new Promise((resolve) => {
    execFile(command, args, { timeout: 30_000, maxBuffer: 4 * 1024 * 1024 }, (error, stdout) => {
      if (error) return resolve({ error: error.message });
      try {
        resolve({ value: JSON.parse(stdout) });
      } catch {
        resolve({ error: `sortie non JSON : ${stdout.slice(0, 120)}` });
      }
    });
  });
}

function watchLocation(onFix) {
  const [command, args] = commandFor("AGENT_CMD_LOCALISATION", ["termux-location", ["-p", "gps", "-r", "updates", "-d", "1000"]]);
  const child = spawn(command, args, { stdio: ["ignore", "pipe", "inherit"] });
  let buffer = "";
  child.stdout.on("data", (chunk) => {
    buffer += chunk.toString();
    let depth = 0;
    let start = -1;
    for (let index = 0; index < buffer.length; index += 1) {
      const char = buffer[index];
      if (char === "{") {
        if (depth === 0) start = index;
        depth += 1;
      } else if (char === "}") {
        depth -= 1;
        if (depth === 0 && start >= 0) {
          try {
            onFix(JSON.parse(buffer.slice(start, index + 1)));
          } catch {}
          buffer = buffer.slice(index + 1);
          index = -1;
          start = -1;
        }
      }
    }
  });
  return child;
}

function frequencyHz(entry) {
  const mhz = Number(entry.frequency_mhz ?? entry.frequency ?? 2437);
  return Math.round(mhz * 1_000_000);
}

function bandwidthHz(entry) {
  const mhz = Number.parseInt(String(entry.channel_bandwidth_mhz ?? "20"), 10);
  return (Number.isFinite(mhz) ? mhz : 20) * 1_000_000;
}

function main() {
  const options = readOptions();
  const state = { socket: null, isOpen: false, fix: null, clockOffsetMs: 0, lastSent: new Map(), task: null, sent: 0, scans: 0, drones: new Set() };
  const now = () => Math.round(Date.now() + state.clockOffsetMs);
  const send = (message) => {
    if (!state.isOpen) return;
    state.socket.send(JSON.stringify(message));
    state.sent += 1;
  };
  const sendPose = () => {
    const fix = state.fix;
    if (!fix || typeof fix.latitude !== "number") return;
    send({
      type: "pose",
      nodeId: options.nodeId,
      t: now(),
      lat: fix.latitude,
      lon: fix.longitude,
      ...(typeof fix.altitude === "number" ? { altM: fix.altitude } : {}),
      ...(typeof fix.accuracy === "number" ? { accM: fix.accuracy } : {}),
      ...(typeof fix.bearing === "number" && fix.speed > 1 ? { headingDeg: fix.bearing } : {}),
    });
  };
  const connect = () => {
    const socket = new WebSocket(options.server);
    state.socket = socket;
    socket.addEventListener("open", () => {
      state.isOpen = true;
      send({
        type: "hello",
        nodeId: options.nodeId,
        name: options.name,
        kind: "phone",
        agentClass: "phone-wifi",
        caps: { sdr: "none", iq: false, calDbm: 0, remoteId: false, radios: ["wifi"], app: "agent-termux 0.1" },
      });
      send({ type: "ping", t0: Date.now() });
      sendPose();
      console.log(`connecté à ${options.server} comme ${options.nodeId}`);
    });
    socket.addEventListener("message", (event) => {
      const message = JSON.parse(String(event.data));
      if (message.type === "pong") {
        const received = Date.now();
        state.clockOffsetMs = (message.t1 - message.t0 + (message.t2 - received)) / 2;
        send({ type: "clock", nodeId: options.nodeId, offsetMs: state.clockOffsetMs, delayMs: received - message.t0 - (message.t2 - message.t1) });
      } else if (message.type === "task") {
        state.task = message.mode === "amplitude" ? { centerHz: message.centerHz, spanHz: message.spanHz, untilMs: message.durationMs > 0 ? Date.now() + message.durationMs : null } : null;
      } else if (message.type === "error") {
        console.log(`erreur serveur : ${message.reason}`);
      }
    });
    socket.addEventListener("close", () => {
      state.isOpen = false;
      setTimeout(connect, 2000);
    });
    socket.addEventListener("error", () => {});
  };

  const scan = async () => {
    const result = await runJson("AGENT_CMD_WIFI", ["termux-wifi-scaninfo", []]);
    if (result.error || !Array.isArray(result.value)) {
      console.log(`scan Wi-Fi impossible : ${result.error ?? JSON.stringify(result.value).slice(0, 200)}`);
      return;
    }
    state.scans += 1;
    const t = now();
    for (const entry of result.value) {
      const bssid = String(entry.bssid ?? "").toLowerCase();
      const ssid = entry.ssid && entry.ssid !== "<unknown ssid>" ? String(entry.ssid) : null;
      const rssi = Number(entry.rssi ?? entry.level);
      if (!bssid || !Number.isFinite(rssi)) continue;
      const match = classifyAccessPoint(ssid, bssid) ?? (options.isSendingAll ? { vendor: "inconnu", model: "point d'accès", reason: "option --tous", confidence: 0.1, signature: "wifi" } : null);
      if (!match) continue;
      if (t - (state.lastSent.get(bssid) ?? -Infinity) < DETECTION_PERIOD_MS) continue;
      state.lastSent.set(bssid, t);
      state.drones.add(ssid ?? bssid);
      const freqHz = frequencyHz(entry);
      const bwHz = bandwidthHz(entry);
      send({
        type: "detection", nodeId: options.nodeId, t, freqHz, bwHz, rssiDb: rssi, snrDb: Math.round((rssi - NOISE_FLOOR_DBM) * 10) / 10,
        signature: match.signature, confidence: match.confidence, source: "wifi-ap", mac: bssid, ssid,
        vendor: match.vendor, model: match.model, reason: match.reason,
      });
      const task = state.task;
      if (task && (task.untilMs === null || Date.now() < task.untilMs) && Math.abs(freqHz - task.centerHz) <= Math.max(task.spanHz, bwHz) / 2) {
        send({ type: "amplitude", nodeId: options.nodeId, t0: t, dtMs: 1000, freqHz, bwHz, samplesDb: [rssi], noiseFloorDb: NOISE_FLOOR_DBM });
      }
    }
    console.log(`scan ${state.scans} : ${result.value.length} points d'accès, drones vus ${[...state.drones].join(", ") || "aucun"}, messages envoyés ${state.sent}${state.fix ? "" : ", GPS en attente"}`);
  };

  connect();
  const location = watchLocation((fix) => {
    state.fix = fix;
  });
  const poseTimer = setInterval(sendPose, 1000);
  const pingTimer = setInterval(() => send({ type: "ping", t0: Date.now() }), 10_000);
  const scanTimer = setInterval(scan, options.periodMs);
  void scan();
  const shutdown = () => {
    clearInterval(poseTimer);
    clearInterval(pingTimer);
    clearInterval(scanTimer);
    location.kill();
    state.socket?.close();
    process.exit(0);
  };
  process.on("SIGINT", shutdown);
  if (options.durationMs > 0) setTimeout(shutdown, options.durationMs);
}

main();
