import macPrefixes from "./bases/prefixes-mac.json";
import networkRules from "./bases/reseaux.json";
import serialPrefixes from "./bases/series-remote-id.json";
import { mergeIdentity, type DroneIdentity } from "../../shared/droneIdentity.ts";

export type SerialEntry = { prefix: string; makerCode: string; vendor: string; model: string | null };
export type MacEntry = { prefix: string; vendor: string };
export type NetworkRuleEntry = { id: string; vendor: string; model: string | null; ssidPattern: string; macPrefix: string | null };

export type NetworkMatch = DroneIdentity & { ruleId: string; isMacConfirmed: boolean };
export type IdentityClues = { uasId?: string | null; ssid?: string | null; mac?: string | null };

type NetworkRule = NetworkRuleEntry & { pattern: RegExp };

const MAKER_CODE_LENGTH = 4;

export type DroneBases = {
  bySerial(serial: string | null | undefined): DroneIdentity | null;
  byMac(mac: string | null | undefined): DroneIdentity | null;
  byNetwork(ssid: string | null | undefined, mac?: string | null): NetworkMatch | null;
  identify(clues: IdentityClues): DroneIdentity | null;
  ruleCount: number;
  invalidRuleIds: string[];
};

export function createDroneBases(serials: readonly SerialEntry[], macs: readonly MacEntry[], rules: readonly NetworkRuleEntry[]): DroneBases {
  const serialsByLength = [...serials].map((entry) => ({ ...entry, prefix: entry.prefix.toUpperCase() })).sort((a, b) => b.prefix.length - a.prefix.length);
  const makers = soleVendorByMakerCode(serialsByLength);
  const macsByLength = [...macs].map((entry) => ({ ...entry, prefix: entry.prefix.toLowerCase() })).sort((a, b) => b.prefix.length - a.prefix.length);
  const compiled = rules.map((rule) => ({ rule, pattern: compile(rule.ssidPattern) }));
  const valid: NetworkRule[] = compiled.flatMap(({ rule, pattern }) => (pattern ? [{ ...rule, macPrefix: rule.macPrefix?.toLowerCase() ?? null, pattern }] : []));
  const invalidRuleIds = compiled.filter(({ pattern }) => pattern === null).map(({ rule }) => rule.id);

  const bySerial = (serial: string | null | undefined): DroneIdentity | null => {
    const normalized = serial?.trim().toUpperCase() ?? "";
    if (normalized.length === 0) return null;
    const entry = serialsByLength.find((candidate) => normalized.startsWith(candidate.prefix));
    if (entry) return { vendor: entry.vendor, model: entry.model };
    const vendor = normalized.length >= MAKER_CODE_LENGTH ? makers.get(normalized.slice(0, MAKER_CODE_LENGTH)) : undefined;
    return vendor ? { vendor, model: null } : null;
  };

  const byMac = (mac: string | null | undefined): DroneIdentity | null => {
    const digits = macDigits(mac);
    if (!digits || isLocallyAdministered(digits)) return null;
    const entry = macsByLength.find((candidate) => digits.startsWith(candidate.prefix));
    return entry ? { vendor: entry.vendor, model: null } : null;
  };

  const byNetwork = (ssid: string | null | undefined, mac?: string | null): NetworkMatch | null => {
    if (!ssid || ssid.trim().length === 0) return null;
    const matching = valid.filter((rule) => rule.pattern.test(ssid));
    if (matching.length === 0) return null;
    const digits = macDigits(mac);
    const confirmed = digits ? matching.find((rule) => rule.macPrefix !== null && digits.startsWith(rule.macPrefix)) : undefined;
    const rule = confirmed ?? matching[0]!;
    return { ruleId: rule.id, vendor: rule.vendor, model: rule.model, isMacConfirmed: confirmed !== undefined };
  };

  const identify = (clues: IdentityClues): DroneIdentity | null => {
    const found = [bySerial(clues.uasId), byNetwork(clues.ssid, clues.mac), byMac(clues.mac)].filter((identity) => identity !== null);
    return found.reduce<DroneIdentity | null>((merged, identity) => mergeIdentity(merged, identity), null);
  };

  return { bySerial, byMac, byNetwork, identify, ruleCount: valid.length, invalidRuleIds };
}

export const droneBases: DroneBases = createDroneBases(serialPrefixes as SerialEntry[], macPrefixes as MacEntry[], networkRules as NetworkRuleEntry[]);

export function isLocallyAdministered(mac: string | null | undefined): boolean {
  const digits = macDigits(mac);
  if (!digits || digits.length < 2) return false;
  return (Number.parseInt(digits.slice(0, 2), 16) & 0x02) !== 0;
}

function macDigits(mac: string | null | undefined): string | null {
  const digits = mac?.trim().toLowerCase().replace(/[^0-9a-f]/g, "") ?? "";
  return digits.length >= 2 ? digits : null;
}

function soleVendorByMakerCode(serials: readonly SerialEntry[]): Map<string, string> {
  const vendors = new Map<string, Set<string>>();
  for (const entry of serials) {
    const code = entry.makerCode.toUpperCase();
    vendors.set(code, (vendors.get(code) ?? new Set()).add(entry.vendor));
  }
  return new Map([...vendors].flatMap(([code, names]) => (names.size === 1 ? [[code, [...names][0]!] as const] : [])));
}

function compile(pattern: string): RegExp | null {
  try {
    return new RegExp(pattern);
  } catch {
    return null;
  }
}
