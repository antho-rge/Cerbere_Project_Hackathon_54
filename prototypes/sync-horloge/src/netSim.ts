export type LinkProfile = {
  baseMs: number;
  jitterMeanMs: number;
  spikeProbability: number;
  spikeMinMs: number;
  spikeMaxMs: number;
};

export type NetworkProfile = { label: string; uplink: LinkProfile; downlink: LinkProfile };

const still: LinkProfile = { baseMs: 0, jitterMeanMs: 0, spikeProbability: 0, spikeMinMs: 0, spikeMaxMs: 0 };

export const networkProfiles = {
  local: { label: "Local, sans simulation", uplink: still, downlink: still },
  wifi: {
    label: "Wi-Fi correct",
    uplink: { baseMs: 2, jitterMeanMs: 1.5, spikeProbability: 0.01, spikeMinMs: 10, spikeMaxMs: 40 },
    downlink: { baseMs: 2, jitterMeanMs: 1.5, spikeProbability: 0.01, spikeMinMs: 10, spikeMaxMs: 40 },
  },
  "5g": {
    label: "5G NSA, bonne couverture",
    uplink: { baseMs: 9, jitterMeanMs: 3, spikeProbability: 0.02, spikeMinMs: 20, spikeMaxMs: 80 },
    downlink: { baseMs: 6, jitterMeanMs: 2, spikeProbability: 0.01, spikeMinMs: 20, spikeMaxMs: 80 },
  },
  "4g": {
    label: "4G, bonne couverture",
    uplink: { baseMs: 22, jitterMeanMs: 6, spikeProbability: 0.03, spikeMinMs: 50, spikeMaxMs: 250 },
    downlink: { baseMs: 14, jitterMeanMs: 4, spikeProbability: 0.02, spikeMinMs: 30, spikeMaxMs: 150 },
  },
  "4g-degrade": {
    label: "4G en bord de cellule, chargée",
    uplink: { baseMs: 45, jitterMeanMs: 20, spikeProbability: 0.1, spikeMinMs: 100, spikeMaxMs: 600 },
    downlink: { baseMs: 25, jitterMeanMs: 10, spikeProbability: 0.05, spikeMinMs: 60, spikeMaxMs: 300 },
  },
} satisfies Record<string, NetworkProfile>;

export type ProfileName = keyof typeof networkProfiles;

export function isProfileName(value: string | null): value is ProfileName {
  return value !== null && value in networkProfiles;
}

export function systematicAsymmetryMs(profile: NetworkProfile): number {
  return (profile.uplink.baseMs - profile.downlink.baseMs) / 2;
}

export type Random = () => number;

export function seededRandom(seed: number): Random {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let mixed = Math.imul(state ^ (state >>> 15), state | 1);
    mixed ^= mixed + Math.imul(mixed ^ (mixed >>> 7), mixed | 61);
    return ((mixed ^ (mixed >>> 14)) >>> 0) / 4_294_967_296;
  };
}

export function drawDelayMs(link: LinkProfile, random: Random): number {
  const jitter = link.jitterMeanMs > 0 ? -link.jitterMeanMs * Math.log(1 - random()) : 0;
  const spike = random() < link.spikeProbability ? link.spikeMinMs + random() * (link.spikeMaxMs - link.spikeMinMs) : 0;
  return link.baseMs + jitter + spike;
}
