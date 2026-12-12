import { antennaGainDb } from "../../shared/antenna.ts";
import { azimuthOfLocal, signedAngleDiffDeg } from "../../shared/geo.ts";
import type { Antenna, Signature, SimEmitterKind, SimParams } from "../../shared/protocol.ts";
import type { EmissionProfile } from "./emission.ts";
import { gaussian, type Rng } from "./random.ts";
import type { ShadowingField } from "./shadowing.ts";

const SPEED_OF_LIGHT = 299_792_458;
const DBM_TO_DBFS = 39;
const SATURATION_DBFS = -2;
const FAST_FADING_SIGMA_DB = 2.5;
const NOISE_RIPPLE_SIGMA_DB = 0.9;
const EMITTER_ANTENNA_GAIN_DBI = 2;
const INTERFERER_BURST_MS = 60;
const AIRBORNE_ALT_M = 10;
const AIR_EXPONENT_BONUS = 0.2;
const GROUND_EXPONENT_PENALTY = 0.4;

export type Tuning = { centerHz: number; spanHz: number };

export type RadioEmitter = {
  emitterId: string;
  x: number;
  y: number;
  altM: number;
  kind: SimEmitterKind;
  profile: EmissionProfile;
};

export type RadioReceiver = {
  x: number;
  y: number;
  altM: number;
  trueHeadingDeg: number;
  antenna: Antenna;
  calibrationDb: number;
  shadowing: ShadowingField;
  fMinHz: number;
  fMaxHz: number;
};

export type Interferer = { freqHz: number; bwHz: number; powerDbfs: number; dutyCycle: number };

export function freeSpaceLossAt1mDb(frequencyHz: number): number {
  return 20 * Math.log10((4 * Math.PI * frequencyHz) / SPEED_OF_LIGHT);
}

export type RadioSource = { x: number; y: number; altM: number };

export function meanReceivedDbm(receiver: RadioReceiver, source: RadioSource, eirpDbm: number, freqHz: number, params: SimParams): number {
  const dx = source.x - receiver.x;
  const dy = source.y - receiver.y;
  const distance = Math.max(1, Math.hypot(dx, dy, source.altM - receiver.altM));
  const pathLoss = freeSpaceLossAt1mDb(freqHz) + 10 * linkExponent(source.altM, params) * Math.log10(distance);
  const offBoresight = Math.abs(signedAngleDiffDeg(azimuthOfLocal(dx, dy), receiver.trueHeadingDeg));
  const rxGain = antennaGainDb(receiver.antenna, offBoresight);
  const shadow = params.shadowingSigmaDb * receiver.shadowing(source.x, source.y);
  return eirpDbm + rxGain - pathLoss + shadow + receiver.calibrationDb;
}

export function meanReceivedDbfs(receiver: RadioReceiver, emitter: RadioEmitter, params: SimParams): number {
  const eirpDbm = emitter.profile.txPowerDbm[emitter.kind] + EMITTER_ANTENNA_GAIN_DBI;
  return meanReceivedDbm(receiver, emitter, eirpDbm, emitter.profile.bandCenterHz, params) + DBM_TO_DBFS;
}

function linkExponent(sourceAltM: number, params: SimParams): number {
  return sourceAltM > AIRBORNE_ALT_M ? Math.max(2, params.pathLossExponent - AIR_EXPONENT_BONUS) : params.pathLossExponent + GROUND_EXPONENT_PENALTY;
}

export function canHear(receiver: RadioReceiver, profile: EmissionProfile): boolean {
  return profile.bandCenterHz >= receiver.fMinHz && profile.bandCenterHz <= receiver.fMaxHz;
}

function overlapsTuning(tuning: Tuning, freqHz: number, bwHz: number): boolean {
  return Math.abs(freqHz - tuning.centerHz) <= tuning.spanHz / 2 + bwHz / 2;
}

function poisson(rng: Rng, mean: number): number {
  if (mean <= 0) return 0;
  const limit = Math.exp(-mean);
  let product = rng();
  let count = 0;
  while (product > limit && count < 200) {
    count += 1;
    product *= rng();
  }
  return count;
}

export function addPowersDb(a: number, b: number): number {
  return 10 * Math.log10(10 ** (a / 10) + 10 ** (b / 10));
}

export type PacketHit = { channelHz: number; bwHz: number; powerDbfs: number; signature: Signature; emitterId?: string };

export function packetHits(
  receiver: RadioReceiver,
  tuning: Tuning,
  emitters: RadioEmitter[],
  params: SimParams,
  windowMs: number,
  rng: Rng,
): PacketHit[] {
  const hits: PacketHit[] = [];
  for (const emitter of emitters) {
    const profile = emitter.profile;
    if (!canHear(receiver, profile)) continue;
    const meanPower = meanReceivedDbfs(receiver, emitter, params);
    if (profile.isContinuous[emitter.kind]) {
      for (const channelHz of profile.channelsHz.slice(0, 1)) {
        if (!overlapsTuning(tuning, channelHz, profile.channelBwHz)) continue;
        hits.push({ channelHz, bwHz: profile.channelBwHz, powerDbfs: meanPower + gaussian(rng) * FAST_FADING_SIGMA_DB, signature: profile.signature });
      }
      continue;
    }
    const packetCount = poisson(rng, (profile.packetsPerSecond[emitter.kind] * windowMs) / 1000);
    for (let packet = 0; packet < packetCount; packet += 1) {
      const channelHz = profile.channelsHz[Math.floor(rng() * profile.channelsHz.length)]!;
      if (!overlapsTuning(tuning, channelHz, profile.channelBwHz)) continue;
      hits.push({ channelHz, bwHz: profile.channelBwHz, powerDbfs: meanPower + gaussian(rng) * FAST_FADING_SIGMA_DB, signature: profile.signature });
    }
  }
  return hits;
}

export function amplitudeSampleDb(hits: PacketHit[], noiseFloorDb: number, rng: Rng): number {
  const noise = noiseFloorDb + gaussian(rng) * NOISE_RIPPLE_SIGMA_DB;
  const strongest = hits.reduce((best, hit) => Math.max(best, hit.powerDbfs), -Infinity);
  if (!Number.isFinite(strongest)) return noise;
  return Math.min(SATURATION_DBFS, addPowersDb(strongest, noise));
}

export function interfererHits(tuning: Tuning, interferers: Interferer[], windowMs: number, rng: Rng): PacketHit[] {
  return interferers
    .filter((interferer) => overlapsTuning(tuning, interferer.freqHz, interferer.bwHz))
    .filter((interferer) => rng() < Math.min(1, (interferer.dutyCycle * windowMs) / INTERFERER_BURST_MS))
    .map((interferer) => ({ channelHz: interferer.freqHz, bwHz: interferer.bwHz, powerDbfs: interferer.powerDbfs + gaussian(rng) * 2, signature: "unknown" as const }));
}

export function spectrumBins(
  tuning: Tuning,
  binCount: number,
  hits: PacketHit[],
  noiseFloorDb: number,
  rng: Rng,
): number[] {
  const binWidth = tuning.spanHz / binCount;
  const startHz = tuning.centerHz - tuning.spanHz / 2;
  const bins = Array.from({ length: binCount }, (_, index) => {
    const edge = Math.abs(index - binCount / 2) / (binCount / 2);
    const rolloff = edge > 0.85 ? -6 * ((edge - 0.85) / 0.15) : 0;
    const dcSpike = index === Math.floor(binCount / 2) ? 4 : 0;
    return noiseFloorDb + rolloff + dcSpike + gaussian(rng) * NOISE_RIPPLE_SIGMA_DB;
  });
  for (const hit of hits) {
    const first = Math.max(0, Math.floor((hit.channelHz - hit.bwHz / 2 - startHz) / binWidth));
    const last = Math.min(binCount - 1, Math.ceil((hit.channelHz + hit.bwHz / 2 - startHz) / binWidth));
    for (let index = first; index <= last; index += 1) {
      const position = (startHz + (index + 0.5) * binWidth - hit.channelHz) / (hit.bwHz / 2);
      const shape = Math.abs(position) <= 1 ? 0 : -20 * (Math.abs(position) - 1);
      const value = Math.min(SATURATION_DBFS, hit.powerDbfs + shape + gaussian(rng) * 1.2);
      bins[index] = Math.max(bins[index]!, addPowersDb(value, noiseFloorDb));
    }
  }
  return bins.map((value) => Math.round(value * 10) / 10);
}
