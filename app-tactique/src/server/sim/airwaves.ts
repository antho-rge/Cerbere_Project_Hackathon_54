import type { EmissionKind, Signature, SimEmitterKind } from "../../shared/protocol.ts";
import { EMISSION_PROFILES, type EmissionProfile } from "./emission.ts";
import type { Rng } from "./random.ts";

export type Packet = {
  emitterId: string;
  startMs: number;
  endMs: number;
  channelHz: number;
  bwHz: number;
  signature: Signature;
};

export type Transmitter = { emitterId: string; kind: SimEmitterKind; emission: EmissionKind };

const PACKET_DURATION_MS: Record<EmissionKind, number> = {
  elrs868: 4,
  elrs433: 5,
  crossfire: 6,
  dji24: 2,
  dji58: 2,
  "wifi-parrot": 1,
};

export function profileOf(transmitter: Transmitter): EmissionProfile {
  return EMISSION_PROFILES[transmitter.emission];
}

export function packetsDuring(transmitters: Transmitter[], startMs: number, endMs: number, rng: Rng): Packet[] {
  const packets: Packet[] = [];
  const windowMs = endMs - startMs;
  for (const transmitter of transmitters) {
    const profile = profileOf(transmitter);
    if (profile.isContinuous[transmitter.kind]) {
      packets.push({ emitterId: transmitter.emitterId, startMs, endMs, channelHz: profile.channelsHz[0]!, bwHz: profile.channelBwHz, signature: profile.signature });
      continue;
    }
    const count = poisson(rng, (profile.packetsPerSecond[transmitter.kind] * windowMs) / 1000);
    for (let index = 0; index < count; index += 1) {
      const packetStart = startMs + rng() * windowMs;
      packets.push({
        emitterId: transmitter.emitterId,
        startMs: packetStart,
        endMs: packetStart + PACKET_DURATION_MS[transmitter.emission],
        channelHz: profile.channelsHz[Math.floor(rng() * profile.channelsHz.length)]!,
        bwHz: profile.channelBwHz,
        signature: profile.signature,
      });
    }
  }
  return packets;
}

function poisson(rng: Rng, mean: number): number {
  if (mean <= 0) return 0;
  const limit = Math.exp(-mean);
  let product = rng();
  let count = 0;
  while (product > limit && count < 500) {
    count += 1;
    product *= rng();
  }
  return count;
}
