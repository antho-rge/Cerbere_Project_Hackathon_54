import { IQ_FORMATS, type CaptureMessage, type IqFormat } from "./protocol.ts";
import { CAPTURE_ID_PATTERN, boundedText, cleanAnalysis } from "./signalAnalysis.ts";

export const MAX_CAPTURE_BYTES = 1024 * 1024;
export const MAX_CAPTURE_BASE64_LENGTH = 4 * Math.ceil(MAX_CAPTURE_BYTES / 3);
const NOTE_LENGTH = 160;
const BASE64_PATTERN = /^[A-Za-z0-9+/]*={0,2}$/;

export type CaptureCheck = { ok: true; message: CaptureMessage } | { ok: false; reason: string };

type Raw = Record<string, unknown>;

export function checkCapture(raw: Raw): CaptureCheck {
  if (typeof raw.nodeId !== "string" || raw.nodeId.length === 0) return refuse("nodeId");
  if (!isFiniteNumber(raw.t)) return refuse("t");
  if (typeof raw.captureId !== "string" || !CAPTURE_ID_PATTERN.test(raw.captureId)) return refuse("captureId");
  if (!isPositive(raw.centerHz)) return refuse("centerHz");
  if (!isPositive(raw.rateHz)) return refuse("rateHz");
  if (typeof raw.format !== "string" || !(IQ_FORMATS as readonly string[]).includes(raw.format)) return refuse("format");
  const data = raw.dataB64;
  if (typeof data !== "string" || data.length === 0 || data.length % 4 !== 0 || !BASE64_PATTERN.test(data)) return refuse("dataB64");
  if (decodedLength(data) > MAX_CAPTURE_BYTES) return refuse("dataB64 (plus de 1 Mio)");
  const analysis = cleanAnalysis(raw.analysis);
  const note = boundedText(raw.note, NOTE_LENGTH);
  return {
    ok: true,
    message: {
      type: "capture",
      nodeId: raw.nodeId,
      t: raw.t,
      captureId: raw.captureId,
      centerHz: raw.centerHz,
      rateHz: raw.rateHz,
      format: raw.format as IqFormat,
      ...(isPositive(raw.freqHz) ? { freqHz: raw.freqHz } : {}),
      ...(isPositive(raw.durationMs) ? { durationMs: raw.durationMs } : {}),
      ...(note ? { note } : {}),
      ...(analysis ? { analysis } : {}),
      dataB64: data,
    },
  };
}

export function decodedLength(base64: string): number {
  const padding = base64.endsWith("==") ? 2 : base64.endsWith("=") ? 1 : 0;
  return (base64.length / 4) * 3 - padding;
}

function refuse(field: string): CaptureCheck {
  return { ok: false, reason: `capture.${field}` };
}

function isPositive(value: unknown): value is number {
  return isFiniteNumber(value) && value > 0;
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}
