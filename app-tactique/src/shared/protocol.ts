export const PROTOCOL_VERSION = 1;

export type NodeKind = "phone" | "sdr" | "central" | "sim" | "ui";
export type TaskMode = "scan" | "amplitude" | "iq";
export type Signature = "elrs" | "crossfire" | "dji" | "wifi" | "analog-video" | "unknown";
export type IqFormat = "cu8" | "cs8" | "cs16";

export type AntennaKind = "omni" | "directive";
export type AgentClass = "phone-wifi" | "pc-wifi" | "sdr-wide" | "sdr-narrow" | "ui";
export type RadioKind = "wifi" | "wifi-monitor" | "ble" | "sdr";
export type DetectionSource = "sdr" | "wifi-ap" | "wifi-frame" | "remoteid";

export type Antenna = {
  kind: AntennaKind;
  gainDbi: number;
  beamwidthDeg: number;
  frontBackDb: number;
};

export type AntennaPreset = { id: string; label: string; antenna: Antenna; note?: string };

export type CapturePoint = {
  targetNodeId: string;
  name: string;
  lat: number;
  lon: number;
  altM?: number | null;
  accM?: number | null;
  aimAzimuthDeg?: number | null;
  antenna?: Antenna | null;
  antennaLabel?: string | null;
  markedBy: string | null;
  markedT: number;
};

export type CapturePointInput = Omit<CapturePoint, "markedBy" | "markedT">;

export type CapturePointMessage = { type: "capturePoint"; point: CapturePoint | null };

export type CameraPost = {
  cameraId: string;
  name: string;
  lat: number;
  lon: number;
  heightM: number | null;
  headingDeg: number | null;
  hfovDeg: number;
  rangeM: number;
  note: string | null;
  updatedT: number;
};

export type CameraInput = {
  cameraId?: string;
  name: string;
  lat: number;
  lon: number;
  heightM?: number | null;
  headingDeg?: number | null;
  hfovDeg?: number;
  rangeM?: number;
  note?: string | null;
};

export type CameraSighting = { cameraId: string; distanceM: number; offAxisDeg: number };

export const CAMERA_DEFAULT_HFOV_DEG = 65;
export const CAMERA_DEFAULT_RANGE_M = 150;
export const CAMERA_MAX_COUNT = 32;

export type StationInfo = {
  nodeId: string;
  name: string;
  agentClass: AgentClass | null;
  sdr: string | null;
  isOnline: boolean;
  capturePoint: CapturePoint | null;
};

export type Caps = {
  sdr?: string;
  fMinHz?: number;
  fMaxHz?: number;
  maxRateHz?: number;
  iq?: boolean;
  calDbm?: number | null;
  antenna?: Antenna;
  radios?: RadioKind[];
  remoteId?: boolean;
  orders?: OrderKind[];
  external?: boolean;
};

export type HelloMessage = {
  type: "hello";
  nodeId: string;
  name: string;
  kind: NodeKind;
  pairedWith?: string;
  caps?: Caps;
  agentClass?: AgentClass;
  token?: string;
};

export type PingMessage = { type: "ping"; t0: number };

export type PoseMessage = {
  type: "pose";
  nodeId: string;
  t: number;
  lat: number;
  lon: number;
  altM?: number;
  accM?: number;
  headingDeg?: number;
  pitchDeg?: number;
  rollDeg?: number;
  headingAccDeg?: number;
  aimAxis?: AimAxis;
  aimAzimuthDeg?: number;
};

export type AimAxis = "top" | "back";

export type SpectrumMark = { freqHz: number; bwHz: number; label?: string | null };

export type SpectrumMessage = {
  type: "spectrum";
  nodeId: string;
  t: number;
  centerHz: number;
  spanHz: number;
  binsDb: number[];
  noiseFloorDb?: number;
  band?: string;
  marks?: SpectrumMark[];
};

export type DetectionMessage = {
  type: "detection";
  nodeId: string;
  t: number;
  freqHz: number;
  bwHz: number;
  rssiDb: number;
  snrDb: number;
  signature: Signature;
  confidence: number;
  source?: DetectionSource;
  mac?: string | null;
  ssid?: string | null;
  uasId?: string | null;
  vendor?: string | null;
  model?: string | null;
  transport?: string | null;
  external?: boolean;
  assumed?: string[];
  hint?: string;
  rangeM?: number;
  rangeSigmaM?: number;
  rangeSource?: RangeSource;
  radialSpeedMs?: number;
  radialSpeedSigmaMs?: number;
  emission?: EmissionRhythm;
  isCalibrated?: boolean;
  analysis?: SignalAnalysis;
};

export type RangeSource = "passive" | "radar" | "fused";
export type EmissionRhythm = "continuous" | "bursty";

export type SignalFamily = "dji-ocusync" | "wifi" | "analog-video" | "fhss-chirp" | "fhss-fsk" | "ofdm" | "unknown";

export type SignalAnalysis = {
  t: number;
  family: SignalFamily;
  label: string;
  confidence: number;
  modulation?: string | null;
  occupiedBwHz?: number | null;
  subcarrierHz?: number | null;
  symbolUs?: number | null;
  cpRatio?: number | null;
  dutyCycle?: number | null;
  burstMs?: number | null;
  burstPeriodMs?: number | null;
  hopRateHz?: number | null;
  paprDb?: number | null;
  videoStandard?: string | null;
  channel?: string | null;
  evidence?: string[];
  sampleRateHz?: number | null;
  durationMs?: number | null;
  captureId?: string | null;
};

export type CaptureMessage = {
  type: "capture";
  nodeId: string;
  t: number;
  captureId: string;
  centerHz: number;
  rateHz: number;
  format: IqFormat;
  freqHz?: number;
  durationMs?: number;
  note?: string;
  analysis?: SignalAnalysis;
  dataB64: string;
};

export type CaptureRef = {
  captureId: string;
  nodeId: string;
  t: number;
  centerHz: number;
  rateHz: number;
  format: IqFormat;
  freqHz: number | null;
  durationMs: number | null;
  bytes: number;
  trackId: string | null;
  analysis: SignalAnalysis | null;
};

export type TrackSample = {
  t: number;
  nodeId: string;
  rssiDb: number | null;
  snrDb: number | null;
  rangeM: number | null;
  lat: number | null;
  lon: number | null;
  errorM: number | null;
};

export type JournalEntry = {
  t: number;
  level: EventLevel;
  kind: string;
  text: string;
  trackId: string | null;
  nodeId: string | null;
  droneId: string | null;
};

export type WifiSighting = {
  mac: string;
  ssid: string | null;
  freqHz: number;
  bwHz?: number;
  rssiDb: number;
  security?: string | null;
  isDrone?: boolean;
};

export type BleSighting = {
  mac: string;
  name: string | null;
  rssiDb: number;
  count?: number;
  serviceUuids?: string[];
  manufacturerIds?: number[];
  isRemoteId?: boolean;
  isLongRange?: boolean;
};

export type SightingsMessage = {
  type: "sightings";
  nodeId: string;
  t: number;
  wifi?: WifiSighting[];
  ble?: BleSighting[];
};

export type AmplitudeMessage = {
  type: "amplitude";
  nodeId: string;
  t0: number;
  dtMs: number;
  freqHz: number;
  bwHz: number;
  samplesDb: number[];
  noiseFloorDb?: number;
  followedSignature?: Signature;
};

export type IqMessage = {
  type: "iq";
  nodeId: string;
  t0: number;
  centerHz: number;
  rateHz: number;
  format: IqFormat;
  dataB64: string;
};

export type BearingMethod = "sweep" | "antenna";

export type BearingMessage = {
  type: "bearing";
  nodeId: string;
  t: number;
  freqHz: number;
  azimuthDeg: number;
  sigmaDeg: number;
  method: BearingMethod;
};

export type ClockReportMessage = {
  type: "clock";
  nodeId: string;
  offsetMs: number;
  delayMs: number;
};

export type RemoteIdDrone = {
  lat: number | null;
  lon: number | null;
  altGeoM?: number | null;
  altBaroM?: number | null;
  heightM?: number | null;
  heightRef?: "ground" | "takeoff";
  speedMs?: number | null;
  vSpeedMs?: number | null;
  trackDeg?: number | null;
  status?: number | string | null;
  tsS?: number | null;
};

export type RemoteIdPilot = {
  lat: number | null;
  lon: number | null;
  altGeoM?: number | null;
  source?: string | null;
};

export type RemoteIdMessage = {
  type: "remoteid";
  nodeId: string;
  t: number;
  transport: string;
  rssiDb: number;
  isRssiKnown?: boolean;
  mac?: string | null;
  uasId?: string | null;
  idType?: string | null;
  uaType?: number | string | null;
  drone?: RemoteIdDrone | null;
  pilot?: RemoteIdPilot | null;
  operatorId?: string | null;
  selfId?: string | null;
  eu?: { category?: number | string | null; class?: number | string | null } | null;
};

export type OrderKind =
  | "watchBand"
  | "lockChannel"
  | "followMac"
  | "captureIq"
  | "bearingSweep"
  | "identify"
  | "decodeDroneId";

export type OrderStatus = "sent" | "accepted" | "running" | "done" | "failed" | "refused";

export type OrderParams = {
  lowHz?: number;
  highHz?: number;
  freqHz?: number;
  centerHz?: number;
  rateHz?: number;
  durationMs?: number;
  mac?: string;
  trackId?: string;
};

export type OrderResult = Record<string, string | number | boolean | null>;

export type OrderStatusMessage = {
  type: "orderStatus";
  orderId: string;
  nodeId: string;
  status: OrderStatus;
  progress?: number | null;
  result?: OrderResult | null;
  reason?: string | null;
};

export type ControlMessage = { type: "control"; command: ControlCommand };

export type ClientMessage =
  | HelloMessage
  | PingMessage
  | PoseMessage
  | SpectrumMessage
  | DetectionMessage
  | AmplitudeMessage
  | IqMessage
  | BearingMessage
  | ClockReportMessage
  | RemoteIdMessage
  | OrderStatusMessage
  | SightingsMessage
  | CaptureMessage
  | ControlMessage;

export type PongMessage = { type: "pong"; t0: number; t1: number; t2: number };

export type TaskMessage = {
  type: "task";
  taskId: string;
  mode: TaskMode;
  centerHz: number;
  spanHz: number;
  durationMs: number;
  trackId?: string;
  scanPlanHz?: [number, number][];
  mac?: string | null;
};

export type OrderMessage = {
  type: "order";
  orderId: string;
  order: OrderKind;
  params: OrderParams;
  issuedBy: string | null;
  t: number;
};

export type OrderProgress = {
  nodeId: string;
  status: OrderStatus;
  progress: number | null;
  result: OrderResult | null;
  reason: string | null;
  updatedT: number;
};

export type OrderState = {
  orderId: string;
  order: OrderKind;
  params: OrderParams;
  issuedBy: string | null;
  issuedT: number;
  perNode: OrderProgress[];
  expiresT?: number;
  isCancelled?: boolean;
};

export type OrderCancelMessage = { type: "orderCancel"; orderId: string };

export type AnnouncedVerdict = "cohérent" | "suspect" | "non vérifiable";

export type DroneStatus = "actif" | "perdu";
export type DronePositionKind = "annoncée" | "mesurée";

export type DroneRecord = {
  droneId: string;
  firstSeenT: number;
  lastSeenT: number;
  status: DroneStatus;
  name: string;
  protocolId: string | null;
  confidence: number;
  identifiers: { uasId: string | null; mac: string | null; ssid: string | null };
  sources: DetectionSource[];
  seenBy: string[];
  trackIds: string[];
  announcedId: string | null;
  position: { lat: number; lon: number; kind: DronePositionKind; cepM: number | null } | null;
  pilot: { lat: number; lon: number } | null;
  isSuspect: boolean;
  weaknessCount: number;
  bandHz?: number | null;
  isSimulated?: boolean;
  verdict?: AnnouncedVerdict | null;
  vendor?: string | null;
  model?: string | null;
  macs?: string[];
};

export type NodeState = {
  nodeId: string;
  name: string;
  kind: NodeKind;
  lat: number | null;
  lon: number | null;
  altM: number | null;
  headingDeg: number | null;
  pitchDeg: number | null;
  lastSeenMs: number;
  rssiDb: number | null;
  mode: TaskMode;
  clockOffsetMs: number | null;
  accM?: number | null;
  headingAccDeg?: number | null;
  noiseFloorDb?: number | null;
  online?: boolean;
  pairedWith?: string | null;
  caps?: Caps;
  isSimulated?: boolean;
  lastPoseMs?: number | null;
  aimAzimuthDeg?: number | null;
  taskCenterHz?: number | null;
  iqBytesPerS?: number;
  agentClass?: AgentClass;
  capturePoint?: CapturePoint | null;
};

export type HeatmapGrid = {
  originLat: number;
  originLon: number;
  cellM: number;
  cols: number;
  rows: number;
  valuesB64: string;
};

export type TrackStatus = "candidate" | "confirmed" | "lost";

export type Ellipse = { majorM: number; minorM: number; angleDeg: number };

export type BearingRay = {
  nodeId: string;
  lat: number;
  lon: number;
  azimuthDeg: number;
  sigmaDeg: number;
  ageMs: number;
};

export type TrackEstimate = {
  lat: number;
  lon: number;
  cep50M: number;
  cep90M: number;
  ellipse?: Ellipse;
  peakLat?: number;
  peakLon?: number;
  isMultimodal?: boolean;
  inputs?: { rss: number; bearings: number; ranges?: number };
  regions?: CredibleRegions;
};

export type CredibleRegions = { p50: [number, number][][]; p90: [number, number][][] };

export type StationReport = {
  nodeId: string;
  freqHz: number;
  bwHz: number;
  rssiDb: number;
  snrDb: number;
  signature: Signature;
  confidence: number;
  hint: string | null;
  rangeM: number | null;
  rangeSigmaM: number | null;
  isExternal: boolean;
  ageMs: number;
  analysis?: SignalAnalysis | null;
  radialSpeedMs?: number | null;
  rangeSource?: RangeSource | null;
};

export type TrackState = {
  trackId: string;
  freqHz: number;
  signature: Signature;
  confirmedBy: string[];
  estimate: TrackEstimate | null;
  heatmap: HeatmapGrid | null;
  status?: TrackStatus;
  detectedBy?: string[];
  iqNodeId?: string | null;
  firstSeenT?: number;
  trail?: [number, number][];
  bearings?: BearingRay[];
  errorM?: number | null;
  truthEmitterId?: string | null;
  source?: DetectionSource;
  mac?: string | null;
  label?: string | null;
  uasId?: string | null;
  ssid?: string | null;
  reports?: StationReport[];
  vendor?: string | null;
  model?: string | null;
  analysis?: SignalAnalysis | null;
  speedMs?: number | null;
  courseDeg?: number | null;
  lastSeenT?: number;
  captureCount?: number;
  positionSource?: PositionSource;
  announcedUasId?: string | null;
  inViewOf?: CameraSighting[];
};

export type PositionSource = "mesurée" | "annoncée";

export type AnnouncedPosition = {
  lat: number;
  lon: number;
  altM: number | null;
  heightM: number | null;
  speedMs: number | null;
  trackDeg: number | null;
};

export type AnnouncedSighting = { nodeId: string; rssiDb: number; ageMs: number };

export type AnnouncedDrone = {
  uasId: string;
  transports: string[];
  mac: string | null;
  drone: AnnouncedPosition | null;
  pilot: { lat: number; lon: number; source: string | null } | null;
  operatorId: string | null;
  selfId: string | null;
  seenBy: AnnouncedSighting[];
  firstSeenT: number;
  lastSeenMs: number;
  trail: [number, number][];
  trackId: string | null;
  gapM: number | null;
  isSuspect: boolean;
  isSimulated?: boolean;
  verdict?: AnnouncedVerdict;
  vendor?: string | null;
  model?: string | null;
};

export type SimEmitterKind = "drone" | "pilot";
export type EmissionKind = "elrs868" | "elrs433" | "crossfire" | "dji24" | "dji58" | "wifi-parrot";

export type SimRemoteId = { isEnabled: boolean; transport: string; spoofOffsetM: number };

export type SimEmitterState = {
  emitterId: string;
  name: string;
  kind: SimEmitterKind;
  emission: EmissionKind;
  lat: number;
  lon: number;
  altM: number;
  linkedTo?: string | null;
  speedMs: number;
  isActive: boolean;
  remoteId?: SimRemoteId | null;
  mac?: string | null;
  uasId?: string | null;
  ssid?: string | null;
};

export type SimParams = {
  noiseFloorDb: number;
  shadowingSigmaDb: number;
  shadowingCorrM: number;
  pathLossExponent: number;
  calibrationSigmaDb: number;
  compassErrorDeg: number;
  packetLoss: number;
  latencyMeanMs: number;
  latencyJitterMs: number;
  timeScale: number;
};

export type FusionParams = {
  pathLossExponent: number;
  shadowingSigmaDb: number;
  bearingSigmaFloorDeg: number;
  forgetting: number;
  rssTemperature: number;
  useRss: boolean;
  useBearings: boolean;
  useRanges?: boolean;
  maxSpeedMs: number;
  assumedAltM: number;
  cellM: number;
};

export type SimState = {
  isEnabled: boolean;
  scenarioId: string | null;
  centerLat: number;
  centerLon: number;
  emitters: SimEmitterState[];
  params: SimParams;
  agentPaths: Record<string, [number, number][]>;
  emitterPaths: Record<string, [number, number][]>;
};

export type EventLevel = "info" | "detection" | "alert" | "warning";

export type EventEntry = { t: number; level: EventLevel; text: string };

export type ReplayStatus = {
  isReplaying: boolean;
  file: string | null;
  positionMs: number;
  durationMs: number;
  speed: number;
  isPaused: boolean;
};

export type StateMessage = {
  type: "state";
  t: number;
  nodes: NodeState[];
  tracks: TrackState[];
  announced?: AnnouncedDrone[];
  drones?: DroneRecord[];
  orders?: OrderState[];
  sim?: SimState;
  fusion?: FusionParams;
  events?: EventEntry[];
  replay?: ReplayStatus;
  recording?: { file: string | null; messageCount: number };
  heard?: HeardCounts;
  cameras?: CameraPost[];
};

export type HeardCounts = { wifi: number; ble: number; drones: number };

export type SpectrumRelayMessage = {
  type: "spectrumRelay";
  nodeId: string;
  t: number;
  centerHz: number;
  spanHz: number;
  binsDb: number[];
  noiseFloorDb: number | null;
  band?: string;
  marks?: SpectrumMark[];
};

export type FeedMessage = {
  type: "feed";
  nodeId: string;
  t0: number;
  dtMs: number;
  freqHz: number;
  samplesDb: number[];
  noiseFloorDb: number | null;
};

export type WelcomeMessage = {
  type: "welcome";
  nodeId: string;
  serverT: number;
  protocol: number;
  publicUrl: string | null;
  scenarios: ScenarioInfo[];
};

export type ErrorMessage = { type: "error"; reason: string };

export type ServerMessage =
  | PongMessage
  | TaskMessage
  | StateMessage
  | OrderMessage
  | OrderCancelMessage
  | SpectrumRelayMessage
  | FeedMessage
  | CapturePointMessage
  | WelcomeMessage
  | ErrorMessage;

export type ScenarioInfo = { id: string; title: string; summary: string };

export type LatLon = { lat: number; lon: number };

export type ControlCommand =
  | { action: "loadScenario"; scenarioId: string }
  | { action: "recenter"; lat: number; lon: number }
  | {
      action: "addAgent";
      lat: number;
      lon: number;
      antenna: AntennaKind;
      sdr: "rtlsdr" | "hackrf" | "rsa306b" | "none";
      agentClass?: AgentClass;
    }
  | { action: "moveAgent"; nodeId: string; lat: number; lon: number }
  | { action: "removeAgent"; nodeId: string }
  | { action: "setAgentPath"; nodeId: string; path: LatLon[] }
  | { action: "setAgentHeading"; nodeId: string; headingDeg: number }
  | { action: "failAgent"; nodeId: string; isFailed: boolean }
  | { action: "addEmitter"; lat: number; lon: number; kind: SimEmitterKind; emission: EmissionKind; altM: number }
  | { action: "moveEmitter"; emitterId: string; lat: number; lon: number }
  | { action: "removeEmitter"; emitterId: string }
  | { action: "setEmitterPath"; emitterId: string; path: LatLon[]; speedMs: number }
  | { action: "setEmitterAlt"; emitterId: string; altM: number }
  | { action: "setEmitterRemoteId"; emitterId: string; remoteId: SimRemoteId | null }
  | { action: "setSimParams"; params: Partial<SimParams> }
  | { action: "setFusionParams"; params: Partial<FusionParams> }
  | { action: "setSimEnabled"; isEnabled: boolean }
  | { action: "attachVirtualSdr"; phoneNodeId: string; antenna: AntennaKind }
  | { action: "detachVirtualSdr"; phoneNodeId: string }
  | { action: "startRecording" }
  | { action: "stopRecording" }
  | { action: "startReplay"; file: string; speed: number }
  | { action: "stopReplay" }
  | { action: "pauseReplay"; isPaused: boolean }
  | { action: "resetTracks" }
  | { action: "issueOrder"; nodeIds: string[]; order: OrderKind; params: OrderParams }
  | { action: "cancelOrder"; orderId: string }
  | { action: "renameDrone"; droneId: string; name: string }
  | { action: "clearDrones" }
  | { action: "watchSpectrum"; nodeIds: string[] | null }
  | { action: "setCapturePoint"; point: CapturePointInput }
  | { action: "clearCapturePoint"; targetNodeId: string }
  | { action: "setCamera"; camera: CameraInput }
  | { action: "removeCamera"; cameraId: string };

export const SIGNATURES: readonly Signature[] = ["elrs", "crossfire", "dji", "wifi", "analog-video", "unknown"];
export const NODE_KINDS: readonly NodeKind[] = ["phone", "sdr", "central", "sim", "ui"];
export const TASK_MODES: readonly TaskMode[] = ["scan", "amplitude", "iq"];
export const IQ_FORMATS: readonly IqFormat[] = ["cu8", "cs8", "cs16"];
export const AGENT_CLASSES: readonly AgentClass[] = ["phone-wifi", "pc-wifi", "sdr-wide", "sdr-narrow", "ui"];
export const DETECTION_SOURCES: readonly DetectionSource[] = ["sdr", "wifi-ap", "wifi-frame", "remoteid"];
export const RANGE_SOURCES: readonly RangeSource[] = ["passive", "radar", "fused"];
export const EMISSION_RHYTHMS: readonly EmissionRhythm[] = ["continuous", "bursty"];
export const SIGNAL_FAMILIES: readonly SignalFamily[] = ["dji-ocusync", "wifi", "analog-video", "fhss-chirp", "fhss-fsk", "ofdm", "unknown"];

export const ORDER_KINDS: readonly OrderKind[] = [
  "watchBand",
  "lockChannel",
  "followMac",
  "captureIq",
  "bearingSweep",
  "identify",
  "decodeDroneId",
];
export const ORDER_STATUSES: readonly OrderStatus[] = ["sent", "accepted", "running", "done", "failed", "refused"];
export const ANNOUNCED_VERDICTS: readonly AnnouncedVerdict[] = ["cohérent", "suspect", "non vérifiable"];
