import { bearingDeg, normalizeDeg } from "../../shared/geo.ts";
import type { SimParams } from "../../shared/protocol.ts";
import type { RadioEmitterWithPosition } from "./agent.ts";
import type { SensedEmitter, SimSensing } from "./orderRunner.ts";
import { canHear, meanReceivedDbfs, meanReceivedDbm, type RadioReceiver } from "./radio.ts";
import { gaussian, type Rng } from "./random.ts";

const SDR_HEARD_MARGIN_DB = 6;
const WIFI_SENSITIVITY_DBM = -92;
const WIFI_NOISE_DBM = -95;
const AP_EIRP_EXTRA_DB = 2;
const SWEEP_EXTRA_SIGMA_DEG = 6;

export type SensingInput = {
  isWifi: boolean;
  lat: number;
  lon: number;
  receiver: RadioReceiver;
  emitters: RadioEmitterWithPosition[];
  params: SimParams;
  noiseDb: number;
  rng: Rng;
};

export function senseAround(input: SensingInput): SimSensing {
  const noiseDb = input.isWifi ? WIFI_NOISE_DBM : input.noiseDb;
  return {
    noiseDb,
    strongestBetween: (lowHz, highHz) => strongestBetween(input, lowHz, highHz),
    macLevelDbm: (mac) => macLevelDbm(input, mac),
  };
}

function strongestBetween(input: SensingInput, lowHz: number, highHz: number): SensedEmitter | null {
  const heard = input.emitters.flatMap((emitter) => {
    const channelHz = emitter.profile.channelsHz.find((hz) => hz + emitter.profile.channelBwHz / 2 >= lowHz && hz - emitter.profile.channelBwHz / 2 <= highHz);
    if (channelHz === undefined) return [];
    const levelDb = levelOf(input, emitter, channelHz);
    if (levelDb === null) return [];
    return [{ emitter, channelHz, levelDb }];
  });
  const best = heard.sort((a, b) => b.levelDb - a.levelDb)[0];
  if (!best) return null;
  const trueAzimuth = bearingDeg(input.lat, input.lon, best.emitter.lat, best.emitter.lon);
  return {
    levelDb: Math.round(best.levelDb * 10) / 10,
    azimuthDeg: normalizeDeg(trueAzimuth + gaussian(input.rng) * (input.params.compassErrorDeg + SWEEP_EXTRA_SIGMA_DEG)),
    emission: best.emitter.profile.emission,
    freqHz: best.channelHz,
    uasId: best.emitter.beacon?.uasId ?? null,
  };
}

function levelOf(input: SensingInput, emitter: RadioEmitterWithPosition, channelHz: number): number | null {
  if (input.isWifi) {
    if (emitter.profile.signature !== "wifi") return null;
    const levelDbm = wifiLevelDbm(input, emitter, channelHz);
    return levelDbm >= WIFI_SENSITIVITY_DBM ? levelDbm : null;
  }
  if (!canHear(input.receiver, emitter.profile)) return null;
  const levelDb = meanReceivedDbfs(input.receiver, emitter, input.params);
  return levelDb - input.noiseDb >= SDR_HEARD_MARGIN_DB ? levelDb : null;
}

function macLevelDbm(input: SensingInput, mac: string): number | null {
  if (!input.isWifi) return null;
  const emitter = input.emitters.find((candidate) => candidate.beacon?.mac === mac.toLowerCase());
  if (!emitter) return null;
  const levelDbm = wifiLevelDbm(input, emitter, emitter.profile.channelsHz[0]!);
  return levelDbm >= WIFI_SENSITIVITY_DBM ? Math.round(levelDbm) : null;
}

function wifiLevelDbm(input: SensingInput, emitter: RadioEmitterWithPosition, channelHz: number): number {
  const eirpDbm = emitter.profile.txPowerDbm[emitter.kind] + AP_EIRP_EXTRA_DB;
  return meanReceivedDbm(input.receiver, emitter, eirpDbm, channelHz, input.params) + gaussian(input.rng) * 2;
}
