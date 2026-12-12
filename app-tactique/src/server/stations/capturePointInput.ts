import type { Antenna, CapturePoint, CapturePointInput } from "../../shared/protocol.ts";

const MAX_NAME_LENGTH = 80;
const MAX_LABEL_LENGTH = 120;

export type CapturePointCheck = { ok: true; point: CapturePoint } | { ok: false; reason: string };

type Stamp = { markedBy: string | null; markedT: number };

export function checkCapturePoint(input: unknown, isTargetKnown: (nodeId: string) => boolean, stamp: Stamp): CapturePointCheck {
  if (typeof input !== "object" || input === null) return refuse("point absent");
  const raw = input as Partial<Record<keyof CapturePointInput, unknown>>;
  const targetNodeId = typeof raw.targetNodeId === "string" ? raw.targetNodeId.trim() : "";
  if (targetNodeId.length === 0) return refuse("poste non précisé");
  if (!isTargetKnown(targetNodeId)) return refuse(`poste inconnu (${targetNodeId})`);
  const name = typeof raw.name === "string" ? raw.name.trim().slice(0, MAX_NAME_LENGTH) : "";
  if (name.length === 0) return refuse("nom vide");
  if (!isWithin(raw.lat, 90)) return refuse("latitude hors limites");
  if (!isWithin(raw.lon, 180)) return refuse("longitude hors limites");
  const antenna = raw.antenna === undefined || raw.antenna === null ? null : asAntenna(raw.antenna);
  if (antenna === undefined) return refuse("antenne invalide");
  return {
    ok: true,
    point: {
      targetNodeId,
      name,
      lat: raw.lat as number,
      lon: raw.lon as number,
      altM: finiteOrNull(raw.altM),
      accM: nonNegativeOrNull(raw.accM),
      aimAzimuthDeg: azimuthOrNull(raw.aimAzimuthDeg),
      antenna,
      antennaLabel: typeof raw.antennaLabel === "string" && raw.antennaLabel.trim() ? raw.antennaLabel.trim().slice(0, MAX_LABEL_LENGTH) : null,
      markedBy: stamp.markedBy,
      markedT: stamp.markedT,
    },
  };
}

function refuse(reason: string): CapturePointCheck {
  return { ok: false, reason };
}

function isWithin(value: unknown, limit: number): value is number {
  return typeof value === "number" && Number.isFinite(value) && Math.abs(value) <= limit;
}

function finiteOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function nonNegativeOrNull(value: unknown): number | null {
  const number = finiteOrNull(value);
  return number !== null && number >= 0 ? number : null;
}

function azimuthOrNull(value: unknown): number | null {
  const number = finiteOrNull(value);
  return number === null ? null : ((number % 360) + 360) % 360;
}

function asAntenna(value: unknown): Antenna | undefined {
  if (typeof value !== "object" || value === null) return undefined;
  const raw = value as Partial<Record<keyof Antenna, unknown>>;
  if (raw.kind !== "omni" && raw.kind !== "directive") return undefined;
  const gainDbi = finiteOrNull(raw.gainDbi);
  if (gainDbi === null) return undefined;
  const beamwidthDeg = finiteOrNull(raw.beamwidthDeg);
  const frontBackDb = finiteOrNull(raw.frontBackDb);
  return {
    kind: raw.kind,
    gainDbi,
    beamwidthDeg: beamwidthDeg !== null && beamwidthDeg > 0 && beamwidthDeg <= 360 ? beamwidthDeg : raw.kind === "omni" ? 360 : 60,
    frontBackDb: frontBackDb !== null && frontBackDb >= 0 ? frontBackDb : 0,
  };
}
