import { acceptsRadioTasks } from "../../shared/agentClass.ts";
import type { AntennaPreset, CapturePoint, CapturePointInput, NodeState } from "../../shared/protocol.ts";
import { classOf } from "./agentClasses.ts";

export const AWAITING_CAPTURE_POINT = "en attente du point de capture";

export function isRadioStation(node: NodeState): boolean {
  return acceptsRadioTasks(classOf(node));
}

export function isAwaitingCapturePoint(node: NodeState): boolean {
  return isRadioStation(node) && !node.capturePoint && (node.lat === null || node.lon === null);
}

export function antennaNameOf(point: CapturePoint): string | null {
  if (point.antennaLabel) return point.antennaLabel;
  if (!point.antenna) return null;
  return point.antenna.kind === "omni" ? `omni ${point.antenna.gainDbi} dBi` : `directive ${point.antenna.gainDbi} dBi`;
}

export function presetIdOf(point: CapturePoint, presets: readonly AntennaPreset[]): string | null {
  return presets.find((preset) => preset.label === point.antennaLabel)?.id ?? null;
}

export function withAntenna(point: CapturePoint, preset: AntennaPreset): CapturePointInput {
  return {
    targetNodeId: point.targetNodeId,
    name: point.name,
    lat: point.lat,
    lon: point.lon,
    altM: point.altM ?? null,
    accM: point.accM ?? null,
    aimAzimuthDeg: point.aimAzimuthDeg ?? null,
    antenna: preset.antenna,
    antennaLabel: preset.label,
  };
}

export function markerNameOf(point: CapturePoint, nodes: readonly NodeState[]): string {
  if (!point.markedBy) return "serveur";
  return nodes.find((node) => node.nodeId === point.markedBy)?.name ?? point.markedBy;
}
