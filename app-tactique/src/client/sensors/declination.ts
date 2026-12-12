import geomagnetism from "geomagnetism";

const NANCY_DECLINATION_DEG = 2.9;
let cache: { key: string; value: number } | null = null;

export function declinationAt(lat: number, lon: number): number {
  const key = `${lat.toFixed(1)}:${lon.toFixed(1)}`;
  if (cache?.key === key) return cache.value;
  try {
    const value = geomagnetism.model(new Date(), { allowOutOfBoundsModel: true }).point([lat, lon]).decl;
    cache = { key, value: Number.isFinite(value) ? value : NANCY_DECLINATION_DEG };
  } catch {
    cache = { key, value: NANCY_DECLINATION_DEG };
  }
  return cache.value;
}
