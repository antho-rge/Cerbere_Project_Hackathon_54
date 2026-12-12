import type { EmissionKind, LatLon, SimEmitterKind, SimRemoteId } from "../../shared/protocol.ts";
import { hashSeed } from "./random.ts";

export const SPOOF_BEARING_DEG = 45;

export type EmitterIdentity = {
  mac: string | null;
  uasId: string | null;
  ssid: string | null;
  vendor: string | null;
  model: string | null;
  hasAccessPoint: boolean;
};

export type EmitterBeacon = EmitterIdentity & {
  remoteId: SimRemoteId | null;
  announcedDrone: LatLon;
  announcedPilot: LatLon | null;
  altM: number;
  speedMs: number;
  trackDeg: number;
};

const VENDOR_OUI: Partial<Record<EmissionKind, string>> = {
  dji24: "60:60:1f",
  dji58: "60:60:1f",
  "wifi-parrot": "90:03:b7",
};

export function identityFor(emitterId: string, emission: EmissionKind, kind: SimEmitterKind): EmitterIdentity {
  if (kind !== "drone") return { mac: null, uasId: null, ssid: null, vendor: null, model: null, hasAccessPoint: false };
  const hash = hashSeed(`${emitterId}:${emission}`);
  const mac = `${VENDOR_OUI[emission] ?? "02:5a:11"}:${hexByte(hash)}:${hexByte(hash >>> 8)}:${hexByte(hash >>> 16)}`;
  const digits = String(hash).padStart(10, "0").slice(-10);
  switch (emission) {
    case "dji24":
    case "dji58":
      return { mac, uasId: `1581F5FJD${digits}X`, ssid: null, vendor: "DJI", model: "Mavic 3", hasAccessPoint: false };
    case "wifi-parrot":
      return { mac, uasId: `PI04${digits}AN`, ssid: `ANAFI-${digits.slice(-7)}`, vendor: "Parrot", model: "Anafi", hasAccessPoint: true };
    default:
      return { mac, uasId: `SIM${digits}`, ssid: null, vendor: null, model: null, hasAccessPoint: false };
  }
}

export function defaultRemoteId(emission: EmissionKind, kind: SimEmitterKind): SimRemoteId | null {
  const isDji = emission === "dji24" || emission === "dji58";
  return kind === "drone" && isDji ? { isEnabled: true, transport: "ble4", spoofOffsetM: 0 } : null;
}

export function sanitizeRemoteId(remoteId: SimRemoteId | null): SimRemoteId | null {
  if (!remoteId) return null;
  const transport = ["ble4", "ble5", "wifi-beacon", "wifi-nan"].includes(remoteId.transport) ? remoteId.transport : "ble4";
  const spoofOffsetM = Number.isFinite(remoteId.spoofOffsetM) ? Math.min(20_000, Math.max(0, remoteId.spoofOffsetM)) : 0;
  return { isEnabled: Boolean(remoteId.isEnabled), transport, spoofOffsetM };
}

function hexByte(value: number): string {
  return (value & 0xff).toString(16).padStart(2, "0");
}
