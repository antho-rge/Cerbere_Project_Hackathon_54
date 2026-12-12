import type { ClientMessage, DetectionMessage, RemoteIdMessage, SimParams, TaskMessage } from "../../shared/protocol.ts";
import type { RadioEmitterWithPosition } from "./agent.ts";
import type { EmitterBeacon } from "./beacon.ts";
import { meanReceivedDbm, type RadioReceiver } from "./radio.ts";
import { gaussian, type Rng } from "./random.ts";

export type WifiListenerClass = "phone-wifi" | "pc-wifi";

type ListenerProfile = { scanMinMs: number; scanMaxMs: number; bleWindowMs: number; bleCatchShare: number; canMonitor: boolean };

const LISTENER_PROFILES: Record<WifiListenerClass, ListenerProfile> = {
  "phone-wifi": { scanMinMs: 3_000, scanMaxMs: 30_000, bleWindowMs: 1_000, bleCatchShare: 0.6, canMonitor: false },
  "pc-wifi": { scanMinMs: 2_000, scanMaxMs: 5_000, bleWindowMs: 1_000, bleCatchShare: 0.9, canMonitor: true },
};

const FRAME_DT_MS = 100;
const FRAME_FLUSH_COUNT = 10;

const BLE_FREQ_HZ = 2_440_000_000;
const RID_WIFI_FREQ_HZ = 2_437_000_000;
const BLE_EIRP_DBM = 4;
const RID_WIFI_EIRP_DBM = 18;
const AP_EIRP_EXTRA_DB = 2;
const BLE_SENSITIVITY_DBM = -97;
const WIFI_SENSITIVITY_DBM = -92;
const WIFI_NOISE_DBM = -95;
const FADING_SIGMA_DB = 3;
const GROUND_ALT_M = 380;

type Send = (message: ClientMessage) => void;

export class WifiListener {
  private readonly nodeId: string;
  private readonly profile: ListenerProfile;
  private readonly rng: Rng;
  private nextScanAt: number | null = null;
  private nextBleAt: number | null = null;
  private nextFrameAt = 0;
  private frameT0 = 0;
  private frameSamples: number[] = [];

  constructor(nodeId: string, listenerClass: WifiListenerClass, rng: Rng) {
    this.nodeId = nodeId;
    this.profile = LISTENER_PROFILES[listenerClass];
    this.rng = rng;
  }

  step(
    endMs: number,
    task: TaskMessage | null,
    receiver: RadioReceiver,
    emitters: RadioEmitterWithPosition[],
    params: SimParams,
    send: Send,
  ): void {
    this.measureFrames(endMs, task, receiver, emitters, params, send);
    this.nextScanAt ??= endMs + this.rng() * this.profile.scanMinMs;
    this.nextBleAt ??= endMs + this.rng() * this.profile.bleWindowMs;
    const beacons = emitters.filter((emitter) => emitter.beacon);
    if (endMs >= this.nextBleAt) {
      this.nextBleAt = endMs + this.profile.bleWindowMs;
      for (const emitter of beacons) this.listenBle(endMs, receiver, emitter, params, send);
    }
    if (endMs >= this.nextScanAt) {
      this.nextScanAt = endMs + this.profile.scanMinMs + this.rng() * (this.profile.scanMaxMs - this.profile.scanMinMs);
      for (const emitter of beacons) this.scanWifi(endMs, receiver, emitter, params, send);
    }
  }

  private measureFrames(
    endMs: number,
    task: TaskMessage | null,
    receiver: RadioReceiver,
    emitters: RadioEmitterWithPosition[],
    params: SimParams,
    send: Send,
  ): void {
    if (!this.profile.canMonitor || task?.mode !== "amplitude") {
      this.frameSamples = [];
      return;
    }
    const inSpan = emitters.filter(
      (emitter) =>
        emitter.beacon?.hasAccessPoint &&
        (!task.mac || emitter.beacon.mac === task.mac) &&
        Math.abs(emitter.profile.channelsHz[0]! - task.centerHz) <= task.spanHz / 2 + emitter.profile.channelBwHz / 2,
    );
    while (this.nextFrameAt <= endMs) {
      if (this.frameSamples.length === 0) this.frameT0 = Math.max(this.nextFrameAt, endMs - FRAME_DT_MS);
      const levels = inSpan.map((emitter) =>
        this.received(receiver, emitter, emitter.profile.txPowerDbm[emitter.kind] + AP_EIRP_EXTRA_DB, emitter.profile.channelsHz[0]!, params),
      );
      const heard = levels.filter((level) => level >= WIFI_SENSITIVITY_DBM);
      this.frameSamples.push(heard.length > 0 ? Math.max(...heard) : WIFI_NOISE_DBM + Math.round(gaussian(this.rng)));
      this.nextFrameAt = Math.max(this.nextFrameAt + FRAME_DT_MS, endMs - FRAME_DT_MS);
    }
    if (this.frameSamples.length < FRAME_FLUSH_COUNT) return;
    send({
      type: "amplitude",
      nodeId: this.nodeId,
      t0: Math.round(this.frameT0),
      dtMs: FRAME_DT_MS,
      freqHz: task.centerHz,
      bwHz: task.spanHz,
      samplesDb: this.frameSamples,
      noiseFloorDb: WIFI_NOISE_DBM,
    });
    this.frameSamples = [];
  }

  private listenBle(t: number, receiver: RadioReceiver, emitter: RadioEmitterWithPosition, params: SimParams, send: Send): void {
    const beacon = emitter.beacon!;
    const remoteId = beacon.remoteId;
    if (!remoteId?.isEnabled || !remoteId.transport.startsWith("ble")) return;
    if (this.rng() > this.profile.bleCatchShare) return;
    const rssiDb = this.received(receiver, emitter, BLE_EIRP_DBM, BLE_FREQ_HZ, params);
    if (rssiDb < BLE_SENSITIVITY_DBM) return;
    send(this.remoteIdMessage(t, beacon, remoteId.transport, rssiDb));
  }

  private scanWifi(t: number, receiver: RadioReceiver, emitter: RadioEmitterWithPosition, params: SimParams, send: Send): void {
    const beacon = emitter.beacon!;
    const remoteId = beacon.remoteId;
    if (remoteId?.isEnabled && remoteId.transport.startsWith("wifi")) {
      const rssiDb = this.received(receiver, emitter, RID_WIFI_EIRP_DBM, RID_WIFI_FREQ_HZ, params);
      if (rssiDb >= WIFI_SENSITIVITY_DBM) send(this.remoteIdMessage(t, beacon, remoteId.transport, rssiDb));
    }
    if (!beacon.hasAccessPoint) return;
    const channelHz = emitter.profile.channelsHz[0]!;
    const eirpDbm = emitter.profile.txPowerDbm[emitter.kind] + AP_EIRP_EXTRA_DB;
    const rssiDb = this.received(receiver, emitter, eirpDbm, channelHz, params);
    if (rssiDb < WIFI_SENSITIVITY_DBM) return;
    send(this.accessPointDetection(t, beacon, channelHz, emitter.profile.channelBwHz, rssiDb));
  }

  private received(receiver: RadioReceiver, emitter: RadioEmitterWithPosition, eirpDbm: number, freqHz: number, params: SimParams): number {
    return Math.round(meanReceivedDbm(receiver, emitter, eirpDbm, freqHz, params) + gaussian(this.rng) * FADING_SIGMA_DB);
  }

  private remoteIdMessage(t: number, beacon: EmitterBeacon, transport: string, rssiDb: number): RemoteIdMessage {
    return {
      type: "remoteid",
      nodeId: this.nodeId,
      t,
      transport,
      rssiDb,
      mac: beacon.mac,
      uasId: beacon.uasId,
      idType: "serial",
      uaType: 2,
      drone: {
        lat: round7(beacon.announcedDrone.lat),
        lon: round7(beacon.announcedDrone.lon),
        altGeoM: Math.round(GROUND_ALT_M + beacon.altM),
        heightM: Math.round(beacon.altM),
        heightRef: "takeoff",
        speedMs: Math.round(beacon.speedMs * 10) / 10,
        trackDeg: Math.round(beacon.trackDeg),
      },
      pilot: beacon.announcedPilot ? { lat: round7(beacon.announcedPilot.lat), lon: round7(beacon.announcedPilot.lon), source: "live" } : null,
      operatorId: beacon.uasId ? `FRA-OP-${beacon.uasId.slice(-6)}` : null,
      selfId: null,
      eu: null,
    };
  }

  private accessPointDetection(t: number, beacon: EmitterBeacon, channelHz: number, bwHz: number, rssiDb: number): DetectionMessage {
    return {
      type: "detection",
      nodeId: this.nodeId,
      t,
      freqHz: channelHz,
      bwHz,
      rssiDb,
      snrDb: rssiDb - WIFI_NOISE_DBM,
      signature: "wifi",
      confidence: 0.9,
      source: "wifi-ap",
      mac: beacon.mac,
      ssid: beacon.ssid,
      vendor: beacon.vendor,
      model: beacon.model,
    };
  }
}

function round7(value: number): number {
  return Math.round(value * 1e7) / 1e7;
}
