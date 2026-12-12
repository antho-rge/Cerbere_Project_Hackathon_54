import { bearingDeg, distanceM, signedAngleDiffDeg } from "../../shared/geo.ts";
import type { NodeState, TrackState } from "../../shared/protocol.ts";
import { isPrecise, isUnresolved } from "../map/trackPrecision.ts";
import type { AppState } from "../state/appState.ts";
import { myRadioNode, primaryTrack } from "../state/appState.ts";
import { formatAzimuth, formatDistance } from "../ui/format.ts";

export type Guidance = {
  track: TrackState | null;
  bearingDeg: number | null;
  distanceM: number | null;
  uncertaintyM: number | null;
  turnDeg: number | null;
  instruction: string;
  detail: string;
  isPrecise: boolean;
};

export type SignalReading = {
  node: NodeState | null;
  rssiDb: number | null;
  noiseFloorDb: number;
  snrDb: number | null;
  level: number | null;
};

const ON_TARGET_DEG = 10;
const FEED_PERCENTILE = 0.9;

function feedLevelDb(samplesDb: number[]): number | undefined {
  if (samplesDb.length === 0) return undefined;
  const sorted = [...samplesDb].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * FEED_PERCENTILE))];
}

export function readSignal(state: AppState): SignalReading {
  const node = myRadioNode(state);
  const feed = node ? state.feeds[node.nodeId] : undefined;
  const feedValue = feed ? feedLevelDb(feed.samplesDb) : undefined;
  const rssiDb = feedValue ?? node?.rssiDb ?? null;
  const noiseFloorDb = feed?.noiseFloorDb ?? node?.noiseFloorDb ?? -95;
  const snrDb = rssiDb === null ? null : rssiDb - noiseFloorDb;
  return { node, rssiDb, noiseFloorDb, snrDb, level: snrDb === null ? null : Math.max(0, Math.min(1, snrDb / 45)) };
}

export function computeGuidance(state: AppState): Guidance {
  const track = primaryTrack(state);
  const pose = state.pose;
  const aim = state.aim;
  if (!track) {
    return { track: null, bearingDeg: null, distanceM: null, uncertaintyM: null, turnDeg: null, instruction: "Aucune menace", detail: "Balaie lentement l'horizon, téléphone devant toi.", isPrecise: false };
  }
  if (!track.estimate) {
    return { track, bearingDeg: null, distanceM: null, uncertaintyM: null, turnDeg: null, instruction: "Signal détecté, position inconnue", detail: "Attends que deux autres nœuds le confirment.", isPrecise: false };
  }
  if (!pose) {
    return { track, bearingDeg: null, distanceM: null, uncertaintyM: track.estimate.cep90M, turnDeg: null, instruction: "Active le GPS", detail: "Sans ta position, impossible de te donner une direction.", isPrecise: false };
  }
  if (isUnresolved(track)) {
    return { track, bearingDeg: null, distanceM: null, uncertaintyM: track.estimate.cep90M, turnDeg: null, instruction: "Position non résolue", detail: `Incertitude de ±${formatDistance(track.estimate.cep90M)}. Fais un relèvement pour la resserrer.`, isPrecise: false };
  }
  const bearing = bearingDeg(pose.lat, pose.lon, track.estimate.lat, track.estimate.lon);
  const distance = distanceM(pose.lat, pose.lon, track.estimate.lat, track.estimate.lon);
  const precise = isPrecise(track);
  const uncertainty = precise ? track.estimate.cep50M : track.estimate.cep90M;
  const isInside = distance < uncertainty;
  const turn = aim ? signedAngleDiffDeg(bearing, aim.aimAzimuthDeg) : null;
  let instruction = `Pointe vers ${formatAzimuth(bearing)}°`;
  if (isInside) instruction = "Tu es dans la zone";
  else if (turn !== null && Math.abs(turn) <= ON_TARGET_DEG) instruction = "Droit devant";
  else if (turn !== null) instruction = `${turn > 0 ? "À droite" : "À gauche"}, ${Math.round(Math.abs(turn))}°`;
  const detail = isInside
    ? `Zone de ±${formatDistance(uncertainty)} autour de toi. Lève les yeux.`
    : `${formatDistance(distance)} au ${formatAzimuth(bearing)}°, ${precise ? "à" : "zone de"} ±${formatDistance(uncertainty)}`;
  return { track, bearingDeg: bearing, distanceM: distance, uncertaintyM: uncertainty, turnDeg: turn, instruction, detail, isPrecise: precise };
}
