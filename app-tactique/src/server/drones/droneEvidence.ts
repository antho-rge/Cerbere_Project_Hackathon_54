import type { AnnouncedDrone, Signature, TrackState } from "../../shared/protocol.ts";
import type { ProtocolEvidence } from "../catalogue/identifyProtocol.ts";

const MAX_VALUES = 8;

export function emptyEvidence(): ProtocolEvidence {
  return { macs: [], ssids: [], labels: [], uasIds: [], transports: [], signatures: [], freqsHz: [] };
}

export function addTrackEvidence(evidence: ProtocolEvidence, track: TrackState): void {
  addValue(evidence.macs, track.mac);
  addValue(evidence.uasIds, track.uasId);
  addValue(evidence.ssids, track.ssid);
  if (track.label && track.label !== track.uasId && track.label !== track.mac && track.label !== track.ssid) addValue(evidence.labels, track.label);
  if (track.signature !== "unknown") addValue<Signature>(evidence.signatures, track.signature);
  addValue(evidence.freqsHz, track.freqHz);
}

export function addAnnouncedEvidence(evidence: ProtocolEvidence, announced: AnnouncedDrone): void {
  addValue(evidence.macs, announced.mac);
  if (announced.uasId !== announced.mac) addValue(evidence.uasIds, announced.uasId);
  for (const transport of announced.transports) addValue(evidence.transports, transport);
}

export function mergeEvidence(into: ProtocolEvidence, from: ProtocolEvidence): void {
  for (const key of Object.keys(into) as (keyof ProtocolEvidence)[]) {
    for (const value of from[key]) addValue(into[key] as unknown[], value);
  }
}

export function addValue<T>(values: T[], value: T | null | undefined): void {
  if (value === null || value === undefined || value === "" || values.includes(value)) return;
  values.push(value);
  if (values.length > MAX_VALUES) values.shift();
}
