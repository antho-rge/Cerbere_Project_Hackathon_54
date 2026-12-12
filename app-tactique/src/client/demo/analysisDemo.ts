import { bearingDeg, distanceM } from "../../shared/geo.ts";
import type { CaptureRef, JournalEntry, SignalAnalysis, StateMessage, TrackSample, TrackState } from "../../shared/protocol.ts";

const OCUSYNC: Omit<SignalAnalysis, "t"> = {
  family: "dji-ocusync",
  label: "OFDM à 15 kHz, 18 MHz occupés : liaison vidéo de type DJI OcuSync",
  confidence: 0.72,
  modulation: "ofdm",
  occupiedBwHz: 18_200_000,
  subcarrierHz: 15_000,
  symbolUs: 66.7,
  cpRatio: 0.07,
  dutyCycle: 0.93,
  paprDb: 9.8,
  evidence: ["corrélation du préfixe cyclique à 66,7 µs", "plateau plat de 18 MHz", "émission quasi continue"],
  sampleRateHz: 56_000_000,
  durationMs: 20,
};

const WIFI: Omit<SignalAnalysis, "t"> = {
  family: "wifi",
  label: "OFDM Wi-Fi 20 MHz, trames balises toutes les 102 ms",
  confidence: 0.9,
  modulation: "ofdm",
  occupiedBwHz: 16_600_000,
  subcarrierHz: 312_500,
  dutyCycle: 0.18,
  burstPeriodMs: 102.4,
  evidence: ["sous-porteuses à 312,5 kHz", "balises périodiques à 102,4 ms"],
};

function motion(track: TrackState): Pick<TrackState, "speedMs" | "courseDeg"> {
  const trail = track.trail ?? [];
  if (trail.length < 6) return {};
  const [lonA, latA] = trail[trail.length - 6]!;
  const [lonB, latB] = trail[trail.length - 1]!;
  const meters = distanceM(latA, lonA, latB, lonB);
  return { speedMs: meters / 5, courseDeg: meters > 2 ? bearingDeg(latA, lonA, latB, lonB) : null };
}

function enrichTrack(track: TrackState, now: number): TrackState {
  const base = track.signature === "dji" ? OCUSYNC : track.signature === "wifi" ? WIFI : null;
  const analysis = base ? { ...base, t: now - 4000 } : track.analysis;
  return {
    ...motion(track),
    ...track,
    analysis,
    lastSeenT: track.lastSeenT ?? now - 800,
    captureCount: track.captureCount ?? (base ? 2 : 0),
    reports: (track.reports ?? []).map((report, index) => ({ ...report, analysis: index === 0 && analysis ? analysis : report.analysis, radialSpeedMs: report.radialSpeedMs ?? (index % 2 === 0 ? -2.4 : 1.1), rangeSource: report.rangeSource ?? "passive" })),
  };
}

export function enrichAnalysis(state: StateMessage): StateMessage {
  latest = state;
  return { ...state, tracks: state.tracks.map((track) => enrichTrack(track, state.t)) };
}

let latest: StateMessage | null = null;

function historyOf(trackId: string): TrackSample[] {
  const track = latest?.tracks.find((item) => item.trackId === trackId);
  if (!track || !latest) return [];
  const now = latest.t;
  const nodes = (track.reports ?? []).map((report) => report.nodeId);
  return nodes.flatMap((nodeId, index) =>
    Array.from({ length: 36 }, (_, step) => {
      const t = now - (35 - step) * 5000;
      const phase = step / 6 + index;
      return { t, nodeId, rssiDb: -78 + index * 6 + Math.sin(phase) * 6 + step * 0.25, snrDb: 12 + Math.sin(phase) * 4, rangeM: index === 2 ? null : 650 - step * 9 + Math.cos(phase) * 30 + index * 180, lat: null, lon: null, errorM: null };
    }),
  );
}

function capturesOf(trackId: string): CaptureRef[] {
  const track = latest?.tracks.find((item) => item.trackId === trackId);
  if (!track?.analysis || !latest) return [];
  const nodeId = track.reports?.[0]?.nodeId ?? latest.nodes[0]?.nodeId ?? "n";
  return [0, 1].map((index) => ({
    captureId: `iq-demo-${trackId}-${index}`,
    nodeId,
    t: latest!.t - (index * 70 + 12) * 1000,
    centerHz: track.freqHz,
    rateHz: 20_000_000,
    format: "cs8",
    freqHz: track.freqHz,
    durationMs: 6,
    bytes: 240_000,
    trackId,
    analysis: track.analysis ?? null,
  }));
}

function journalOf(): JournalEntry[] {
  if (!latest) return [];
  const now = latest.t;
  const tracks = latest.tracks;
  const node = latest.nodes.find((item) => item.kind !== "ui");
  const generated: JournalEntry[] = [
    ...tracks.slice(0, 4).map((track, index) => ({ t: now - (index + 1) * 47_000, level: "alert" as const, kind: "piste", text: `Piste ${track.label ?? track.trackId} confirmée par ${track.confirmedBy.length} postes`, trackId: track.trackId, nodeId: null, droneId: null })),
    ...(latest.drones ?? []).slice(0, 3).map((drone, index) => ({ t: now - (index + 2) * 61_000, level: "detection" as const, kind: "drone", text: `Drone inscrit au registre : ${drone.name}`, trackId: null, nodeId: null, droneId: drone.droneId })),
    ...(node ? [{ t: now - 302_000, level: "warning" as const, kind: "poste", text: `${node.name} : liaison reprise après 14 s de silence`, trackId: null, nodeId: node.nodeId, droneId: null }] : []),
    ...tracks.filter((track) => track.analysis).slice(0, 2).map((track, index) => ({ t: now - (index + 1) * 83_000, level: "info" as const, kind: "capture", text: `Extrait I/Q reçu pour ${track.label ?? track.trackId}, 6 ms à 20 Méch/s`, trackId: track.trackId, nodeId: null, droneId: null })),
  ];
  const events = (latest.events ?? []).map((event) => ({ t: event.t, level: event.level, kind: "événement", text: event.text, trackId: null, nodeId: null, droneId: null }));
  return [...generated, ...events].sort((a, b) => b.t - a.t);
}

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
}

function demoResponse(url: URL): Response | null {
  const history = url.pathname.match(/^\/api\/tracks\/([^/]+)\/history$/);
  if (history) return json({ samples: historyOf(decodeURIComponent(history[1]!)) });
  if (url.pathname === "/api/captures") return json({ captures: capturesOf(url.searchParams.get("trackId") ?? "") });
  if (url.pathname === "/api/journal") {
    const level = url.searchParams.get("level");
    const kind = url.searchParams.get("kind");
    const text = (url.searchParams.get("q") ?? "").toLowerCase();
    const entries = journalOf().filter((entry) => (!level || entry.level === level) && (!kind || entry.kind === kind) && (!text || entry.text.toLowerCase().includes(text)));
    return json({ entries, total: entries.length });
  }
  return null;
}

export function installDemoRoutes(): void {
  const original = window.fetch.bind(window);
  const patched = async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url, location.href);
    const response = await original(input, init);
    if (response.status !== 404 || url.origin !== location.origin) return response;
    return demoResponse(url) ?? response;
  };
  window.fetch = Object.assign(patched, { preconnect: original.preconnect ?? (() => undefined) }) as typeof fetch;
}
