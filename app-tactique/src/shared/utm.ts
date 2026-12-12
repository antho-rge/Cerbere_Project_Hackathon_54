import { DEG } from "./geo.ts";

const SEMI_MAJOR_M = 6_378_137;
const FLATTENING = 1 / 298.257223563;
const SCALE_FACTOR = 0.9996;
const FALSE_EASTING_M = 500_000;
const FALSE_NORTHING_SOUTH_M = 10_000_000;
const ECC_SQUARED = FLATTENING * (2 - FLATTENING);
const ECC_PRIME_SQUARED = ECC_SQUARED / (1 - ECC_SQUARED);
const BAND_LETTERS = "CDEFGHJKLMNPQRSTUVWXX";
const COLUMN_SETS = ["ABCDEFGH", "JKLMNPQR", "STUVWXYZ"];
const ROW_LETTERS = "ABCDEFGHJKLMNPQRSTUV";
const HUNDRED_KM = 100_000;

export type Utm = { zone: number; isNorth: boolean; easting: number; northing: number };

export function utmZoneOf(lon: number): number {
  return Math.min(60, Math.max(1, Math.floor((lon + 180) / 6) + 1));
}

export function centralMeridianDeg(zone: number): number {
  return (zone - 1) * 6 - 180 + 3;
}

export function toUtm(lat: number, lon: number, forcedZone?: number): Utm {
  const zone = forcedZone ?? utmZoneOf(lon);
  const phi = lat * DEG;
  const lambda = lon * DEG;
  const lambda0 = centralMeridianDeg(zone) * DEG;
  const sinPhi = Math.sin(phi);
  const cosPhi = Math.cos(phi);
  const tanPhi = Math.tan(phi);
  const n = SEMI_MAJOR_M / Math.sqrt(1 - ECC_SQUARED * sinPhi * sinPhi);
  const t = tanPhi * tanPhi;
  const c = ECC_PRIME_SQUARED * cosPhi * cosPhi;
  const a = cosPhi * (lambda - lambda0);
  const m = meridionalArc(phi);
  const easting =
    SCALE_FACTOR * n * (a + ((1 - t + c) * a ** 3) / 6 + ((5 - 18 * t + t * t + 72 * c - 58 * ECC_PRIME_SQUARED) * a ** 5) / 120) +
    FALSE_EASTING_M;
  const rawNorthing =
    SCALE_FACTOR *
    (m +
      n *
        tanPhi *
        ((a * a) / 2 + ((5 - t + 9 * c + 4 * c * c) * a ** 4) / 24 + ((61 - 58 * t + t * t + 600 * c - 330 * ECC_PRIME_SQUARED) * a ** 6) / 720));
  const isNorth = lat >= 0;
  return { zone, isNorth, easting, northing: isNorth ? rawNorthing : rawNorthing + FALSE_NORTHING_SOUTH_M };
}

export function fromUtm(utm: Utm): { lat: number; lon: number } {
  const x = utm.easting - FALSE_EASTING_M;
  const y = utm.isNorth ? utm.northing : utm.northing - FALSE_NORTHING_SOUTH_M;
  const m = y / SCALE_FACTOR;
  const mu = m / (SEMI_MAJOR_M * (1 - ECC_SQUARED / 4 - (3 * ECC_SQUARED ** 2) / 64 - (5 * ECC_SQUARED ** 3) / 256));
  const e1 = (1 - Math.sqrt(1 - ECC_SQUARED)) / (1 + Math.sqrt(1 - ECC_SQUARED));
  const phi1 =
    mu +
    ((3 * e1) / 2 - (27 * e1 ** 3) / 32) * Math.sin(2 * mu) +
    ((21 * e1 * e1) / 16 - (55 * e1 ** 4) / 32) * Math.sin(4 * mu) +
    ((151 * e1 ** 3) / 96) * Math.sin(6 * mu) +
    ((1097 * e1 ** 4) / 512) * Math.sin(8 * mu);
  const sinPhi1 = Math.sin(phi1);
  const cosPhi1 = Math.cos(phi1);
  const tanPhi1 = Math.tan(phi1);
  const c1 = ECC_PRIME_SQUARED * cosPhi1 * cosPhi1;
  const t1 = tanPhi1 * tanPhi1;
  const n1 = SEMI_MAJOR_M / Math.sqrt(1 - ECC_SQUARED * sinPhi1 * sinPhi1);
  const r1 = (SEMI_MAJOR_M * (1 - ECC_SQUARED)) / (1 - ECC_SQUARED * sinPhi1 * sinPhi1) ** 1.5;
  const d = x / (n1 * SCALE_FACTOR);
  const lat =
    phi1 -
    ((n1 * tanPhi1) / r1) *
      ((d * d) / 2 -
        ((5 + 3 * t1 + 10 * c1 - 4 * c1 * c1 - 9 * ECC_PRIME_SQUARED) * d ** 4) / 24 +
        ((61 + 90 * t1 + 298 * c1 + 45 * t1 * t1 - 252 * ECC_PRIME_SQUARED - 3 * c1 * c1) * d ** 6) / 720);
  const lon =
    centralMeridianDeg(utm.zone) * DEG +
    (d - ((1 + 2 * t1 + c1) * d ** 3) / 6 + ((5 - 2 * c1 + 28 * t1 - 3 * c1 * c1 + 8 * ECC_PRIME_SQUARED + 24 * t1 * t1) * d ** 5) / 120) /
      cosPhi1;
  return { lat: lat / DEG, lon: lon / DEG };
}

function meridionalArc(phi: number): number {
  const e2 = ECC_SQUARED;
  return (
    SEMI_MAJOR_M *
    ((1 - e2 / 4 - (3 * e2 * e2) / 64 - (5 * e2 ** 3) / 256) * phi -
      ((3 * e2) / 8 + (3 * e2 * e2) / 32 + (45 * e2 ** 3) / 1024) * Math.sin(2 * phi) +
      ((15 * e2 * e2) / 256 + (45 * e2 ** 3) / 1024) * Math.sin(4 * phi) -
      ((35 * e2 ** 3) / 3072) * Math.sin(6 * phi))
  );
}

export function latitudeBand(lat: number): string {
  const index = Math.floor((Math.max(-80, Math.min(83.99, lat)) + 80) / 8);
  return BAND_LETTERS[index] ?? "X";
}

export function hundredKmSquare(zone: number, easting: number, northing: number): string {
  const set = ((zone - 1) % 6) + 1;
  const columns = COLUMN_SETS[(set - 1) % 3] ?? "ABCDEFGH";
  const columnLetter = columns[Math.floor(easting / HUNDRED_KM) - 1] ?? "?";
  const rowOffset = set % 2 === 0 ? 5 : 0;
  const rowLetter = ROW_LETTERS[(Math.floor(northing / HUNDRED_KM) + rowOffset) % 20] ?? "?";
  return columnLetter + rowLetter;
}

export function toMgrs(lat: number, lon: number, digits = 5): string {
  const utm = toUtm(lat, lon);
  const square = hundredKmSquare(utm.zone, utm.easting, utm.northing);
  const divisor = 10 ** (5 - digits);
  const east = Math.floor((utm.easting % HUNDRED_KM) / divisor).toString().padStart(digits, "0");
  const north = Math.floor((utm.northing % HUNDRED_KM) / divisor).toString().padStart(digits, "0");
  return `${utm.zone}${latitudeBand(lat)} ${square} ${east} ${north}`;
}
