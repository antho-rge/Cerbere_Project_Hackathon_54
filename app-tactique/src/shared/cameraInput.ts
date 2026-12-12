import type { CameraInput } from "./protocol.ts";

export const CAMERA_ID_PATTERN = /^[a-z0-9-]{1,40}$/;
export const CAMERA_NAME_MAX = 40;
export const CAMERA_NOTE_MAX = 160;
export const CAMERA_HFOV_RANGE = { min: 1, max: 179 } as const;
export const CAMERA_RANGE_M_RANGE = { min: 5, max: 5_000 } as const;
export const CAMERA_HEIGHT_M_RANGE = { min: -100, max: 1_000 } as const;

export type CameraInputCheck = { ok: true; input: CameraInput } | { ok: false; reason: string };

export function checkCameraInput(value: unknown): CameraInputCheck {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return refuse("caméra absente");
  const raw = value as Record<string, unknown>;
  const input: CameraInput = { name: "", lat: 0, lon: 0 };
  if (raw.cameraId !== undefined && raw.cameraId !== null) {
    if (typeof raw.cameraId !== "string" || !CAMERA_ID_PATTERN.test(raw.cameraId)) return refuse("identifiant invalide (1 à 40 caractères a-z, 0-9, -)");
    input.cameraId = raw.cameraId;
  }
  const name = typeof raw.name === "string" ? raw.name.trim() : "";
  if (name.length === 0) return refuse("nom vide");
  if (name.length > CAMERA_NAME_MAX) return refuse(`nom trop long (${CAMERA_NAME_MAX} caractères au plus)`);
  input.name = name;
  if (!isWithin(raw.lat, -90, 90)) return refuse("latitude hors limites");
  if (!isWithin(raw.lon, -180, 180)) return refuse("longitude hors limites");
  input.lat = raw.lat;
  input.lon = raw.lon;
  if ("heightM" in raw && raw.heightM !== undefined) {
    if (raw.heightM !== null && !isWithin(raw.heightM, CAMERA_HEIGHT_M_RANGE.min, CAMERA_HEIGHT_M_RANGE.max)) return refuse("hauteur hors limites");
    input.heightM = raw.heightM;
  }
  if ("headingDeg" in raw && raw.headingDeg !== undefined) {
    if (raw.headingDeg !== null && !isFiniteNumber(raw.headingDeg)) return refuse("azimut invalide");
    input.headingDeg = raw.headingDeg === null ? null : normalizeHeading(raw.headingDeg);
  }
  if (raw.hfovDeg !== undefined) {
    if (!isWithin(raw.hfovDeg, CAMERA_HFOV_RANGE.min, CAMERA_HFOV_RANGE.max)) return refuse(`angle de champ hors limites (${CAMERA_HFOV_RANGE.min} à ${CAMERA_HFOV_RANGE.max}°)`);
    input.hfovDeg = raw.hfovDeg;
  }
  if (raw.rangeM !== undefined) {
    if (!isWithin(raw.rangeM, CAMERA_RANGE_M_RANGE.min, CAMERA_RANGE_M_RANGE.max)) return refuse(`portée hors limites (${CAMERA_RANGE_M_RANGE.min} à ${CAMERA_RANGE_M_RANGE.max} m)`);
    input.rangeM = raw.rangeM;
  }
  if ("note" in raw && raw.note !== undefined) {
    if (raw.note !== null && typeof raw.note !== "string") return refuse("note invalide");
    const note = typeof raw.note === "string" ? raw.note.trim() : "";
    if (note.length > CAMERA_NOTE_MAX) return refuse(`note trop longue (${CAMERA_NOTE_MAX} caractères au plus)`);
    input.note = note.length > 0 ? note : null;
  }
  return { ok: true, input };
}

export function checkCameraId(value: unknown): string | null {
  return typeof value === "string" && CAMERA_ID_PATTERN.test(value) ? value : null;
}

export function normalizeHeading(value: number): number {
  const wrapped = value % 360;
  const positive = wrapped < 0 ? wrapped + 360 : wrapped;
  return positive >= 360 ? 0 : positive;
}

function refuse(reason: string): CameraInputCheck {
  return { ok: false, reason };
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function isWithin(value: unknown, min: number, max: number): value is number {
  return isFiniteNumber(value) && value >= min && value <= max;
}
