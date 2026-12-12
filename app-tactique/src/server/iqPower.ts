import { base64ToBytes } from "../shared/codec.ts";
import type { IqFormat, IqMessage } from "../shared/protocol.ts";

export const ASSUMED_FFT_BINS = 256;
const BLOCKS_PER_SNIPPET = 32;
const MIN_BLOCK_SAMPLES = 64;

export type DerivedAmplitude = { dtMs: number; samplesDb: number[] };

export function decodeIq(format: IqFormat, bytes: Uint8Array): Float32Array {
  if (format === "cu8") return Float32Array.from(bytes, (byte) => (byte - 127.5) / 127.5);
  if (format === "cs8") return Float32Array.from(new Int8Array(bytes.buffer, bytes.byteOffset, bytes.byteLength), (value) => value / 128);
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const values = new Float32Array(Math.floor(bytes.byteLength / 2));
  for (let index = 0; index < values.length; index += 1) values[index] = view.getInt16(index * 2, true) / 32768;
  return values;
}

export function amplitudeFromIq(message: IqMessage): DerivedAmplitude | null {
  const values = decodeIq(message.format, base64ToBytes(message.dataB64));
  const complexCount = Math.floor(values.length / 2);
  if (complexCount < MIN_BLOCK_SAMPLES || message.rateHz <= 0) return null;
  const blockSamples = Math.max(MIN_BLOCK_SAMPLES, Math.floor(complexCount / BLOCKS_PER_SNIPPET));
  const samplesDb: number[] = [];
  const binCorrectionDb = 10 * Math.log10(ASSUMED_FFT_BINS);
  for (let start = 0; start + blockSamples <= complexCount; start += blockSamples) {
    let power = 0;
    for (let index = start; index < start + blockSamples; index += 1) {
      const i = values[2 * index]!;
      const q = values[2 * index + 1]!;
      power += i * i + q * q;
    }
    samplesDb.push(Math.round((10 * Math.log10(Math.max(1e-12, power / blockSamples)) - binCorrectionDb) * 10) / 10);
  }
  return { dtMs: (blockSamples / message.rateHz) * 1000, samplesDb };
}
