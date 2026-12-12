import { OMNI_ANTENNA } from "../../shared/antenna.ts";
import type { Antenna, NodeState } from "../../shared/protocol.ts";
import { isLongLost } from "../ui/format.ts";

export type AntennaAim = { antenna: Antenna; azimuthDeg: number | null };

export function antennaAim(host: NodeState, radio: NodeState): AntennaAim {
  const antenna = radio.caps?.antenna ?? host.caps?.antenna ?? OMNI_ANTENNA;
  const azimuthDeg = host.aimAzimuthDeg ?? radio.aimAzimuthDeg ?? host.headingDeg ?? radio.headingDeg ?? null;
  return { antenna, azimuthDeg };
}

export function ridingHostOf(node: NodeState, everyone: readonly NodeState[]): NodeState | null {
  if (!node.pairedWith || node.capturePoint) return null;
  const host = everyone.find((candidate) => candidate.nodeId === node.pairedWith && candidate.kind !== "ui");
  return host && !isLongLost(host) ? host : null;
}
