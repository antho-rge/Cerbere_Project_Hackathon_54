import { bytesToBase64 } from "../../shared/codec.ts";
import { ASSUMED_FFT_BINS } from "../iqPower.ts";
import { gaussian, type Rng } from "./random.ts";

export type IqTone = { offsetHz: number; powerDbfs: number; bwHz: number; binWidthHz: number };

export function synthesizeCu8(sampleCount: number, rateHz: number, noiseFloorDb: number, tones: IqTone[], rng: Rng): string {
  const binGainDb = 10 * Math.log10(ASSUMED_FFT_BINS);
  const noiseSigma = Math.sqrt(10 ** ((noiseFloorDb + binGainDb) / 10) / 2);
  const amplitudes = tones.map((tone) => {
    const coveredBins = Math.max(1, tone.bwHz / tone.binWidthHz);
    return Math.sqrt(10 ** ((tone.powerDbfs + 10 * Math.log10(coveredBins)) / 10));
  });
  const bytes = new Uint8Array(sampleCount * 2);
  for (let index = 0; index < sampleCount; index += 1) {
    let i = gaussian(rng) * noiseSigma;
    let q = gaussian(rng) * noiseSigma;
    tones.forEach((tone, toneIndex) => {
      const phase = (2 * Math.PI * tone.offsetHz * index) / rateHz;
      i += amplitudes[toneIndex]! * Math.cos(phase);
      q += amplitudes[toneIndex]! * Math.sin(phase);
    });
    bytes[2 * index] = toByte(i);
    bytes[2 * index + 1] = toByte(q);
  }
  return bytesToBase64(bytes);
}

function toByte(value: number): number {
  return Math.max(0, Math.min(255, Math.round(value * 127.5 + 127.5)));
}
