import type { DetectionMessage, StationReport } from "../shared/protocol.ts";

export const REPORT_LIFETIME_MS = 12_000;
export const HINT_MAX_LENGTH = 120;

type HeldReport = { report: Omit<StationReport, "ageMs">; receivedAt: number };

export class StationReportBook {
  private readonly held = new Map<string, HeldReport>();

  note(message: DetectionMessage, isExternalStation: boolean, now: number): void {
    this.held.set(message.nodeId, { report: reportFromDetection(message, isExternalStation), receivedAt: now });
  }

  prune(now: number): void {
    for (const [nodeId, entry] of this.held) {
      if (now - entry.receivedAt > REPORT_LIFETIME_MS) this.held.delete(nodeId);
    }
  }

  clear(): void {
    this.held.clear();
  }

  latest(): { report: Omit<StationReport, "ageMs">; receivedAt: number }[] {
    return [...this.held.values()];
  }

  list(now: number): StationReport[] {
    return [...this.held.values()]
      .filter((entry) => now - entry.receivedAt <= REPORT_LIFETIME_MS)
      .sort((a, b) => b.receivedAt - a.receivedAt)
      .map((entry) => ({ ...entry.report, ageMs: Math.max(0, now - entry.receivedAt) }));
  }
}

export function reportFromDetection(message: DetectionMessage, isExternalStation: boolean): Omit<StationReport, "ageMs"> {
  const rangeM = positiveOrNull(message.rangeM);
  return {
    nodeId: message.nodeId,
    freqHz: message.freqHz,
    bwHz: message.bwHz,
    rssiDb: message.rssiDb,
    snrDb: message.snrDb,
    signature: message.signature,
    confidence: message.confidence,
    hint: cleanHint(message.hint),
    rangeM,
    rangeSigmaM: rangeM === null ? null : nonNegativeOrNull(message.rangeSigmaM),
    isExternal: message.external === true || isExternalStation,
    analysis: message.analysis ?? null,
    radialSpeedMs: finiteOrNull(message.radialSpeedMs),
    rangeSource: rangeM === null ? null : (message.rangeSource ?? null),
  };
}

function cleanHint(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  if (trimmed.length === 0) return null;
  return trimmed.length > HINT_MAX_LENGTH ? trimmed.slice(0, HINT_MAX_LENGTH) : trimmed;
}

function positiveOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? value : null;
}

function finiteOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function nonNegativeOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : null;
}
