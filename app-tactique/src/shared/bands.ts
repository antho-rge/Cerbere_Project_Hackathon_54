export type Band = { bandId: string; label: string; lowHz: number; highHz: number };

export const BANDS: readonly Band[] = [
  { bandId: "433", label: "433 MHz", lowHz: 432_900_000, highHz: 434_900_000 },
  { bandId: "868", label: "868 MHz", lowHz: 862_900_000, highHz: 870_000_000 },
  { bandId: "915", label: "915 MHz", lowHz: 902_000_000, highHz: 928_000_000 },
  { bandId: "2400", label: "2,4 GHz", lowHz: 2_400_000_000, highHz: 2_483_500_000 },
  { bandId: "5800", label: "5,8 GHz", lowHz: 5_725_000_000, highHz: 5_875_000_000 },
];

export function bandOfFrequency(freqHz: number): Band | null {
  return BANDS.find((band) => freqHz >= band.lowHz && freqHz <= band.highHz) ?? null;
}

export function bandCenterHz(band: Band): number {
  return (band.lowHz + band.highHz) / 2;
}

export function bandSpanHz(band: Band): number {
  return band.highHz - band.lowHz;
}

export function canTune(fMinHz: number | undefined, fMaxHz: number | undefined, freqHz: number): boolean {
  return freqHz >= (fMinHz ?? 24_000_000) && freqHz <= (fMaxHz ?? 1_750_000_000);
}

export const FOCUS_BAND_IDS: readonly string[] = ["2400", "5800"];
const LEGACY_SCAN_BAND_IDS: readonly string[] = ["433", "868"];

export const WIFI_RANGES_HZ: readonly [number, number][] = [
  [2_400_000_000, 2_483_500_000],
  [5_150_000_000, 5_895_000_000],
];

export function isWifiFrequency(freqHz: number): boolean {
  return WIFI_RANGES_HZ.some(([lowHz, highHz]) => freqHz >= lowHz && freqHz <= highHz);
}

export function scanPlanFor(fMinHz: number | undefined, fMaxHz: number | undefined): [number, number][] {
  const tunable = (bandIds: readonly string[]) =>
    BANDS.filter((band) => bandIds.includes(band.bandId) && canTune(fMinHz, fMaxHz, bandCenterHz(band)));
  const focus = tunable(FOCUS_BAND_IDS);
  const bands = focus.length > 0 ? focus : tunable(LEGACY_SCAN_BAND_IDS);
  return bands.map((band) => [band.lowHz, band.highHz] as [number, number]);
}

export function formatMhz(freqHz: number): string {
  if (freqHz >= 1e9) return `${(freqHz / 1e9).toFixed(3).replace(".", ",")} GHz`;
  return `${(freqHz / 1e6).toFixed(1).replace(".", ",")} MHz`;
}
