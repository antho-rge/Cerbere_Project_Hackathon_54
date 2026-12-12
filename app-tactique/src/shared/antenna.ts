import type { Antenna, AntennaPreset } from "./protocol.ts";

export const OMNI_ANTENNA: Antenna = { kind: "omni", gainDbi: 2, beamwidthDeg: 360, frontBackDb: 0 };
export const YAGI_ANTENNA: Antenna = { kind: "directive", gainDbi: 9, beamwidthDeg: 60, frontBackDb: 18 };

const PARABOLIC_ROLLOFF_DB = 12;

export function antennaGainDb(antenna: Antenna, offBoresightDeg: number): number {
  if (antenna.kind === "omni") return antenna.gainDbi;
  const ratio = offBoresightDeg / antenna.beamwidthDeg;
  const attenuation = Math.min(antenna.frontBackDb, PARABOLIC_ROLLOFF_DB * ratio * ratio);
  return antenna.gainDbi - attenuation;
}

export function isDirective(antenna: Antenna | undefined): antenna is Antenna {
  return antenna?.kind === "directive";
}

export function relativeRange(antenna: Antenna, offBoresightDeg: number): number {
  return 10 ** ((antennaGainDb(antenna, offBoresightDeg) - OMNI_ANTENNA.gainDbi) / 20);
}

export const ANTENNA_PRESETS: readonly AntennaPreset[] = [
  { id: "mars-ma-wo-uwb", label: "MARS MA-WO-UWB (omni large bande)", antenna: { kind: "omni", gainDbi: 3, beamwidthDeg: 360, frontBackDb: 0 }, note: "gain nominal à vérifier sur la fiche du constructeur" },
  { id: "fouet", label: "Fouet ou télescopique (omni)", antenna: { kind: "omni", gainDbi: 0, beamwidthDeg: 360, frontBackDb: 0 } },
  { id: "omni-wifi", label: "Omni Wi-Fi 5 dBi", antenna: { kind: "omni", gainDbi: 5, beamwidthDeg: 360, frontBackDb: 0 } },
  { id: "yagi", label: "Yagi", antenna: YAGI_ANTENNA },
  { id: "reflecteur-coin", label: "Omni avec réflecteur en coin", antenna: { kind: "directive", gainDbi: 9, beamwidthDeg: 70, frontBackDb: 15 }, note: "valable à 2,4 GHz ; à mesurer sur un point d'accès connu" },
  { id: "panneau", label: "Panneau ou patch", antenna: { kind: "directive", gainDbi: 8, beamwidthDeg: 75, frontBackDb: 15 } },
];
