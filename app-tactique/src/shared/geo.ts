export const EARTH_RADIUS_M = 6_371_008.8;
export const DEG = Math.PI / 180;

export type Point2 = { x: number; y: number };

export type LocalFrame = {
  originLat: number;
  originLon: number;
  metersPerDegLat: number;
  metersPerDegLon: number;
};

export function makeLocalFrame(originLat: number, originLon: number): LocalFrame {
  return {
    originLat,
    originLon,
    metersPerDegLat: EARTH_RADIUS_M * DEG,
    metersPerDegLon: EARTH_RADIUS_M * DEG * Math.cos(originLat * DEG),
  };
}

export function toLocal(frame: LocalFrame, lat: number, lon: number): Point2 {
  return {
    x: (lon - frame.originLon) * frame.metersPerDegLon,
    y: (lat - frame.originLat) * frame.metersPerDegLat,
  };
}

export function fromLocal(frame: LocalFrame, x: number, y: number): { lat: number; lon: number } {
  return {
    lat: frame.originLat + y / frame.metersPerDegLat,
    lon: frame.originLon + x / frame.metersPerDegLon,
  };
}

export function distanceM(latA: number, lonA: number, latB: number, lonB: number): number {
  const dLat = (latB - latA) * DEG;
  const dLon = (lonB - lonA) * DEG;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(latA * DEG) * Math.cos(latB * DEG) * Math.sin(dLon / 2) ** 2;
  return 2 * EARTH_RADIUS_M * Math.asin(Math.min(1, Math.sqrt(h)));
}

export function bearingDeg(latA: number, lonA: number, latB: number, lonB: number): number {
  const phiA = latA * DEG;
  const phiB = latB * DEG;
  const dLon = (lonB - lonA) * DEG;
  const y = Math.sin(dLon) * Math.cos(phiB);
  const x = Math.cos(phiA) * Math.sin(phiB) - Math.sin(phiA) * Math.cos(phiB) * Math.cos(dLon);
  return normalizeDeg(Math.atan2(y, x) / DEG);
}

export function destination(lat: number, lon: number, azimuthDeg: number, distance: number): { lat: number; lon: number } {
  const delta = distance / EARTH_RADIUS_M;
  const theta = azimuthDeg * DEG;
  const phi1 = lat * DEG;
  const lambda1 = lon * DEG;
  const phi2 = Math.asin(Math.sin(phi1) * Math.cos(delta) + Math.cos(phi1) * Math.sin(delta) * Math.cos(theta));
  const lambda2 =
    lambda1 + Math.atan2(Math.sin(theta) * Math.sin(delta) * Math.cos(phi1), Math.cos(delta) - Math.sin(phi1) * Math.sin(phi2));
  return { lat: phi2 / DEG, lon: lambda2 / DEG };
}

export function normalizeDeg(value: number): number {
  const wrapped = value % 360;
  return wrapped < 0 ? wrapped + 360 : wrapped;
}

export function signedAngleDiffDeg(a: number, b: number): number {
  const diff = normalizeDeg(a - b);
  return diff > 180 ? diff - 360 : diff;
}

export function azimuthOfLocal(dx: number, dy: number): number {
  return normalizeDeg(Math.atan2(dx, dy) / DEG);
}

export function cardinalFr(azimuth: number): string {
  const names = ["nord", "nord-est", "est", "sud-est", "sud", "sud-ouest", "ouest", "nord-ouest"];
  return names[Math.round(normalizeDeg(azimuth) / 45) % 8] ?? "nord";
}
