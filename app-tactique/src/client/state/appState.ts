import type { ClockEstimate } from "../../shared/clockSync.ts";
import type {
  AimAxis,
  DroneRecord,
  OrderKind,
  OrderParams,
  FeedMessage,
  NodeState,
  ScenarioInfo,
  SpectrumRelayMessage,
  StateMessage,
  TrackState,
} from "../../shared/protocol.ts";
import type { CameraPlacement, CameraPreview } from "./cameras.ts";
import type { Navigation } from "./navigation.ts";
import { Store } from "./store.ts";

export type Version = "jour" | "nuit";
export type View = "operateur" | "commandement";
export type Basemap = "tactique" | "plan-ign" | "ortho" | "opentopomap";
export type RenderMode = "heatmap" | "ellipse" | "point" | "faisceaux" | "combine";
export type ConnectionStatus = "connexion" | "ouvert" | "coupe";
export type PermissionLevel = "inconnu" | "demande" | "accorde" | "refuse" | "indisponible";
export type OrientationSource = "aucune" | "absolute-sensor" | "deviceorientationabsolute" | "ios-compass" | "simulee";

export type LocalPose = {
  lat: number;
  lon: number;
  altM: number | null;
  accM: number | null;
  t: number;
};

export type LocalAim = {
  aimAzimuthDeg: number;
  aimElevationDeg: number;
  topHeadingDeg: number;
  rollDeg: number;
  spreadDeg: number;
  declinationDeg: number;
  t: number;
};

export type SensorStatus = {
  gps: PermissionLevel;
  orientation: PermissionLevel;
  orientationSource: OrientationSource;
  wakeLock: "actif" | "inactif" | "indisponible";
  gpsError: string | null;
};

export type Settings = {
  version: Version;
  isDialOnly: boolean;
  view: View;
  basemap: Basemap;
  render: RenderMode;
  aimAxis: AimAxis;
  smoothing: number;
  headingOffsetDeg: number;
  showTruth: boolean;
  showCameras: boolean;
  isSoundOn: boolean;
  isFollowingMe: boolean;
  name: string;
};

export type AppState = {
  settings: Settings;
  selfNodeId: string;
  connection: ConnectionStatus;
  reconnectInMs: number | null;
  server: StateMessage | null;
  serverReceivedAt: number;
  scenarios: ScenarioInfo[];
  publicUrl: string | null;
  clock: ClockEstimate | null;
  pose: LocalPose | null;
  aim: LocalAim | null;
  sensors: SensorStatus;
  selectedNodeId: string | null;
  selectedTrackId: string | null;
  selectedEmitterId: string | null;
  spectra: Record<string, SpectrumRelayMessage>;
  lastSpectrum: SpectrumRelayMessage | null;
  spectrumTick: number;
  feeds: Record<string, FeedMessage>;
  lastError: string | null;
  isAuthRefused: boolean;
  navigation: Navigation;
  selectedDroneId: string | null;
  orderDraft: OrderDraft | null;
  selectedCameraId: string | null;
  cameraPreview: CameraPreview | null;
  cameraPlacement: CameraPlacement | null;
};

export type OrderDraft = { order: OrderKind; params: OrderParams; nodeIds: string[]; t: number };

export type AppStore = Store<AppState>;

export function createAppStore(settings: Settings, selfNodeId: string, navigation: Navigation = { sheet: "carte", panel: "pistes" }): AppStore {
  return new Store<AppState>({
    settings,
    selfNodeId,
    connection: "connexion",
    reconnectInMs: null,
    server: null,
    serverReceivedAt: 0,
    scenarios: [],
    publicUrl: null,
    clock: null,
    pose: null,
    aim: null,
    sensors: { gps: "inconnu", orientation: "inconnu", orientationSource: "aucune", wakeLock: "inactif", gpsError: null },
    selectedNodeId: null,
    selectedTrackId: null,
    selectedEmitterId: null,
    spectra: {},
    lastSpectrum: null,
    spectrumTick: 0,
    feeds: {},
    lastError: null,
    isAuthRefused: false,
    navigation,
    selectedDroneId: null,
    orderDraft: null,
    selectedCameraId: null,
    cameraPreview: null,
    cameraPlacement: null,
  });
}

export function updateSettings(store: AppStore, patch: Partial<Settings>): void {
  store.set({ settings: { ...store.get().settings, ...patch } });
}

export function nodes(state: AppState): NodeState[] {
  return state.server?.nodes ?? [];
}

export function tracks(state: AppState): TrackState[] {
  return state.server?.tracks ?? [];
}

export function myRadioNode(state: AppState): NodeState | null {
  const all = nodes(state);
  const self = all.find((node) => node.nodeId === state.selfNodeId);
  if (self && self.rssiDb !== null) return self;
  return all.find((node) => node.pairedWith === state.selfNodeId) ?? self ?? null;
}

export function primaryTrack(state: AppState): TrackState | null {
  const all = tracks(state).filter((track) => track.status !== "lost");
  const selected = all.find((track) => track.trackId === state.selectedTrackId);
  if (selected) return selected;
  const confirmed = all.filter((track) => track.status === "confirmed" || track.confirmedBy.length >= 2);
  const pool = confirmed.length > 0 ? confirmed : all;
  return [...pool].sort((a, b) => (a.estimate?.cep50M ?? 1e9) - (b.estimate?.cep50M ?? 1e9))[0] ?? null;
}

export function drones(state: AppState): DroneRecord[] {
  return state.server?.drones ?? [];
}

export function selectedDrone(state: AppState): DroneRecord | null {
  return drones(state).find((drone) => drone.droneId === state.selectedDroneId) ?? null;
}

export type MapFocus = { trackId: string | null; uasId: string | null };

export function mapFocus(state: AppState): MapFocus {
  const active = tracks(state).filter((track) => track.status !== "lost");
  const drone = selectedDrone(state);
  if (drone) {
    const trackId = drone.trackIds.find((id) => active.some((track) => track.trackId === id)) ?? null;
    return { trackId, uasId: drone.announcedId };
  }
  const track = primaryTrack(state);
  if (!track) return { trackId: null, uasId: null };
  const linked = (state.server?.announced ?? []).find((item) => item.trackId === track.trackId);
  return { trackId: track.trackId, uasId: track.uasId ?? linked?.uasId ?? null };
}
