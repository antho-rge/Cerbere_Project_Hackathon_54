import type { SpectrumMark, SpectrumMessage } from "./protocol.ts";
import { boundedText } from "./signalAnalysis.ts";

export const MAX_SPECTRUM_BINS = 1024;
export const MAX_SPECTRUM_MARKS = 16;
const BAND_PATTERN = /^[A-Za-z0-9._-]{1,16}$/;
const MARK_LABEL_LENGTH = 40;

export type SpectrumCheck = { ok: true; message: SpectrumMessage } | { ok: false; reason: string };

type Raw = Record<string, unknown>;

export function checkSpectrum(raw: Raw): SpectrumCheck {
  const bins = raw.binsDb as number[];
  if (bins.length > MAX_SPECTRUM_BINS) return { ok: false, reason: `spectrum.binsDb (plus de ${MAX_SPECTRUM_BINS} cases)` };
  const cleaned: Raw = { ...raw };
  if (typeof raw.band === "string" && BAND_PATTERN.test(raw.band)) cleaned.band = raw.band;
  else delete cleaned.band;
  const marks = cleanMarks(raw.marks);
  if (marks) cleaned.marks = marks;
  else delete cleaned.marks;
  return { ok: true, message: cleaned as unknown as SpectrumMessage };
}

function cleanMarks(value: unknown): SpectrumMark[] | null {
  if (!Array.isArray(value)) return null;
  const marks: SpectrumMark[] = [];
  for (const entry of value) {
    if (marks.length >= MAX_SPECTRUM_MARKS) break;
    if (typeof entry !== "object" || entry === null) continue;
    const { freqHz, bwHz, label } = entry as Raw;
    if (!isPositive(freqHz) || !isNonNegative(bwHz)) continue;
    marks.push({ freqHz, bwHz, label: boundedText(label, MARK_LABEL_LENGTH) });
  }
  return marks;
}

function isPositive(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value > 0;
}

function isNonNegative(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0;
}
