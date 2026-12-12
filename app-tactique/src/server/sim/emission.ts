import type { EmissionKind, Signature, SimEmitterKind } from "../../shared/protocol.ts";

export type EmissionProfile = {
  emission: EmissionKind;
  label: string;
  signature: Signature;
  channelsHz: number[];
  channelBwHz: number;
  bandCenterHz: number;
  bandSpanHz: number;
  packetsPerSecond: Record<SimEmitterKind, number>;
  txPowerDbm: Record<SimEmitterKind, number>;
  isContinuous: Record<SimEmitterKind, boolean>;
};

function channelGrid(firstHz: number, spacingHz: number, count: number): number[] {
  return Array.from({ length: count }, (_, index) => firstHz + index * spacingHz);
}

function bandOf(channels: number[], bwHz: number): { bandCenterHz: number; bandSpanHz: number } {
  const low = Math.min(...channels) - bwHz / 2;
  const high = Math.max(...channels) + bwHz / 2;
  return { bandCenterHz: (low + high) / 2, bandSpanHz: high - low };
}

function profile(base: Omit<EmissionProfile, "bandCenterHz" | "bandSpanHz">): EmissionProfile {
  return { ...base, ...bandOf(base.channelsHz, base.channelBwHz) };
}

export const EMISSION_PROFILES: Record<EmissionKind, EmissionProfile> = {
  elrs868: profile({
    emission: "elrs868",
    label: "ELRS 868 MHz",
    signature: "elrs",
    channelsHz: channelGrid(863_275_000, 525_000, 13),
    channelBwHz: 500_000,
    packetsPerSecond: { pilot: 150, drone: 150 / 16 },
    txPowerDbm: { pilot: 24, drone: 17 },
    isContinuous: { pilot: false, drone: false },
  }),
  elrs433: profile({
    emission: "elrs433",
    label: "ELRS 433 MHz",
    signature: "elrs",
    channelsHz: channelGrid(433_420_000, 200_000, 8),
    channelBwHz: 250_000,
    packetsPerSecond: { pilot: 100, drone: 100 / 16 },
    txPowerDbm: { pilot: 20, drone: 14 },
    isContinuous: { pilot: false, drone: false },
  }),
  crossfire: profile({
    emission: "crossfire",
    label: "Crossfire 868 MHz",
    signature: "crossfire",
    channelsHz: channelGrid(865_000_000, 250_000, 16),
    channelBwHz: 200_000,
    packetsPerSecond: { pilot: 50, drone: 50 / 8 },
    txPowerDbm: { pilot: 27, drone: 17 },
    isContinuous: { pilot: false, drone: false },
  }),
  dji24: profile({
    emission: "dji24",
    label: "DJI 2,4 GHz",
    signature: "dji",
    channelsHz: channelGrid(2_410_000_000, 10_000_000, 7),
    channelBwHz: 10_000_000,
    packetsPerSecond: { pilot: 200, drone: 0 },
    txPowerDbm: { pilot: 19, drone: 20 },
    isContinuous: { pilot: false, drone: true },
  }),
  dji58: profile({
    emission: "dji58",
    label: "DJI 5,8 GHz",
    signature: "dji",
    channelsHz: channelGrid(5_745_000_000, 20_000_000, 5),
    channelBwHz: 20_000_000,
    packetsPerSecond: { pilot: 200, drone: 0 },
    txPowerDbm: { pilot: 19, drone: 20 },
    isContinuous: { pilot: false, drone: true },
  }),
  "wifi-parrot": profile({
    emission: "wifi-parrot",
    label: "Wi-Fi Parrot 2,4 GHz",
    signature: "wifi",
    channelsHz: [2_437_000_000],
    channelBwHz: 20_000_000,
    packetsPerSecond: { pilot: 30, drone: 0 },
    txPowerDbm: { pilot: 15, drone: 18 },
    isContinuous: { pilot: false, drone: true },
  }),
};

export const EMISSION_KINDS = Object.keys(EMISSION_PROFILES) as EmissionKind[];
