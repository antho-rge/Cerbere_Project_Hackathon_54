import { SIGNAL_FAMILIES, type Signature, type SignalAnalysis, type SignalFamily } from "./protocol.ts";

export const ANALYSIS_LIMITS = {
  labelLength: 160,
  shortTextLength: 40,
  evidenceCount: 8,
  evidenceLength: 160,
} as const;

export const CAPTURE_ID_PATTERN = /^[A-Za-z0-9._-]{1,80}$/;

const FAMILY_SIGNATURES: Record<SignalFamily, Signature> = {
  "dji-ocusync": "dji",
  wifi: "wifi",
  "analog-video": "analog-video",
  "fhss-chirp": "elrs",
  "fhss-fsk": "unknown",
  ofdm: "unknown",
  unknown: "unknown",
};

const FAMILY_LABELS: Record<SignalFamily, string> = {
  "dji-ocusync": "liaison DJI OcuSync",
  wifi: "Wi-Fi",
  "analog-video": "vidéo analogique",
  "fhss-chirp": "sauts de fréquence à chirps (type ELRS)",
  "fhss-fsk": "sauts de fréquence FSK",
  ofdm: "OFDM",
  unknown: "forme inconnue",
};

const NUMERIC_FIELDS = [
  "occupiedBwHz",
  "subcarrierHz",
  "symbolUs",
  "cpRatio",
  "dutyCycle",
  "burstMs",
  "burstPeriodMs",
  "hopRateHz",
  "paprDb",
  "sampleRateHz",
  "durationMs",
] as const;

type Raw = Record<string, unknown>;

export function signatureOfFamily(family: SignalFamily): Signature {
  return FAMILY_SIGNATURES[family];
}

export function familyLabel(family: SignalFamily): string {
  return FAMILY_LABELS[family];
}

export function cleanFamily(value: unknown): SignalFamily | null {
  if (typeof value !== "string") return null;
  const normalized = value.trim().toLowerCase().replaceAll("_", "-");
  return (SIGNAL_FAMILIES as readonly string[]).includes(normalized) ? (normalized as SignalFamily) : null;
}

export function cleanAnalysis(value: unknown): SignalAnalysis | null {
  if (!isRecord(value)) return null;
  const family = cleanFamily(value.family);
  if (!family || !isFiniteNumber(value.t)) return null;
  const analysis: SignalAnalysis = {
    t: value.t,
    family,
    label: boundedText(value.label, ANALYSIS_LIMITS.labelLength) ?? familyLabel(family),
    confidence: isFiniteNumber(value.confidence) ? clamp01(value.confidence) : 0,
    modulation: boundedText(value.modulation, ANALYSIS_LIMITS.shortTextLength),
    videoStandard: boundedText(value.videoStandard, ANALYSIS_LIMITS.shortTextLength),
    channel: boundedText(value.channel, ANALYSIS_LIMITS.shortTextLength),
    evidence: evidenceOf(value.evidence),
    captureId: captureIdOrNull(value.captureId),
  };
  for (const field of NUMERIC_FIELDS) analysis[field] = isFiniteNumber(value[field]) ? value[field] : null;
  return analysis;
}

export function isSaferAnalysis(candidate: SignalAnalysis, held: SignalAnalysis | null, freshnessMs: number): boolean {
  if (!held) return true;
  if (candidate.t - held.t > freshnessMs) return true;
  return candidate.confidence >= held.confidence;
}

export function captureIdOrNull(value: unknown): string | null {
  return typeof value === "string" && CAPTURE_ID_PATTERN.test(value) ? value : null;
}

function evidenceOf(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value
    .map((item) => boundedText(item, ANALYSIS_LIMITS.evidenceLength))
    .filter((item): item is string => item !== null)
    .slice(0, ANALYSIS_LIMITS.evidenceCount);
}

export function boundedText(value: unknown, maxLength: number): string | null {
  if (typeof value !== "string") return null;
  const cleaned = value.replace(/[\u0000-\u001f\u007f]/g, " ").trim();
  if (cleaned.length === 0) return null;
  return cleaned.length > maxLength ? cleaned.slice(0, maxLength) : cleaned;
}

function clamp01(value: number): number {
  return Math.min(1, Math.max(0, value));
}

function isRecord(value: unknown): value is Raw {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}
