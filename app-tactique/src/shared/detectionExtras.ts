import { EMISSION_RHYTHMS, RANGE_SOURCES, type DetectionMessage } from "./protocol.ts";
import { cleanAnalysis } from "./signalAnalysis.ts";

export const MAX_RADIAL_SPEED_MS = 150;

type Raw = Record<string, unknown>;

export function cleanDetection(raw: Raw): DetectionMessage {
  const cleaned: Raw = { ...raw };
  const analysis = cleanAnalysis(raw.analysis);
  assignOrDrop(cleaned, "analysis", analysis);
  assignOrDrop(cleaned, "rangeM", finiteOrNull(raw.rangeM));
  assignOrDrop(cleaned, "rangeSigmaM", finiteOrNull(raw.rangeSigmaM));
  assignOrDrop(cleaned, "rangeSource", choiceOrNull(raw.rangeSource, RANGE_SOURCES));
  assignOrDrop(cleaned, "radialSpeedMs", boundedSpeed(raw.radialSpeedMs));
  assignOrDrop(cleaned, "radialSpeedSigmaMs", nonNegativeOrNull(raw.radialSpeedSigmaMs));
  assignOrDrop(cleaned, "emission", choiceOrNull(raw.emission, EMISSION_RHYTHMS));
  assignOrDrop(cleaned, "isCalibrated", typeof raw.isCalibrated === "boolean" ? raw.isCalibrated : null);
  return cleaned as unknown as DetectionMessage;
}

function assignOrDrop(target: Raw, field: string, value: unknown): void {
  if (value === null) delete target[field];
  else target[field] = value;
}

function finiteOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function nonNegativeOrNull(value: unknown): number | null {
  const number = finiteOrNull(value);
  return number !== null && number >= 0 ? number : null;
}

function boundedSpeed(value: unknown): number | null {
  const number = finiteOrNull(value);
  return number !== null && Math.abs(number) <= MAX_RADIAL_SPEED_MS ? number : null;
}

function choiceOrNull<T extends string>(value: unknown, choices: readonly T[]): T | null {
  return typeof value === "string" && (choices as readonly string[]).includes(value) ? (value as T) : null;
}
