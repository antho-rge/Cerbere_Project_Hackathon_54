import { isSdrClass } from "../shared/agentClass.ts";
import { bandCenterHz, canTune, isWifiFrequency, type Band } from "../shared/bands.ts";
import type { Signature } from "../shared/protocol.ts";
import type { NodeRecord } from "./registry.ts";

export function canMeasureBand(record: NodeRecord, band: Band, signature: Signature): boolean {
  const centerHz = bandCenterHz(band);
  const isTunable = canTune(record.caps.fMinHz, record.caps.fMaxHz, centerHz);
  if (isSdrClass(record.agentClass)) return isTunable;
  if (record.agentClass === "pc-wifi") return isTunable && signature === "wifi" && isWifiFrequency(centerHz);
  return false;
}

export function isCalibrated(record: NodeRecord): boolean {
  return typeof record.caps.calDbm === "number";
}

export function comparableGroup<T extends { nodeId: string; isDetected: boolean }>(
  observations: T[],
  isCalibratedNode: (nodeId: string) => boolean,
): T[] {
  const calibrated = observations.filter((observation) => isCalibratedNode(observation.nodeId));
  const relative = observations.filter((observation) => !isCalibratedNode(observation.nodeId));
  const detectedCount = (group: T[]) => group.filter((observation) => observation.isDetected).length;
  return detectedCount(calibrated) >= detectedCount(relative) && calibrated.length > 0 ? calibrated : relative;
}
