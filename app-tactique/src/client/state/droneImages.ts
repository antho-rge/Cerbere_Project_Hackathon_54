import type { Signature } from "../../shared/protocol.ts";

export type DroneCategory = "pliable" | "fpv" | "professionnel" | "aile-fixe" | "grand-public" | "inconnu";

export type DroneImage = {
  id: string;
  vendor: string;
  model: string;
  category: DroneCategory;
  aliases: string[];
  file: string;
  author: string;
  license: string;
  licenseUrl: string | null;
  source: string;
};

export type DroneImageManifest = { images: DroneImage[] };

export type DroneIdentity = { vendor?: string | null; model?: string | null };

const VENDOR_FAMILIES: readonly [RegExp, string][] = [
  [/\bdji\b/, "dji"],
  [/\bryze\b/, "ryze"],
  [/\bparrot\b/, "parrot"],
  [/\bautel\b/, "autel"],
];

const VENDOR_NOISE = /\b(sz|technology|technologies|tech|robotics|inc|sa|ltd|co|drones?|uav)\b/g;

export function normalizeName(text: string): string {
  return text
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/\([^)]*\)/g, " ")
    .replace(/([a-z])(\d)/g, "$1 $2")
    .replace(/(\d)([a-z]{2,})/g, "$1 $2")
    .replace(/[^a-z0-9]+/g, " ")
    .trim()
    .replace(/\s+/g, " ");
}

function vendorFamily(text: string): string | null {
  const normalized = normalizeName(text);
  return VENDOR_FAMILIES.find(([pattern]) => pattern.test(normalized))?.[1] ?? null;
}

export function vendorKey(vendor: string | null | undefined): string | null {
  if (!vendor) return null;
  const family = vendorFamily(vendor);
  if (family) return family;
  const normalized = normalizeName(vendor);
  const rest = normalized.replace(VENDOR_NOISE, " ").trim().split(" ")[0];
  return rest || null;
}

function modelKey(model: string, vendor: string | null): string {
  let normalized = normalizeName(model);
  for (const [pattern] of VENDOR_FAMILIES) normalized = normalized.replace(pattern, " ");
  if (vendor) normalized = normalized.replace(new RegExp(`\\b${vendor}\\b`, "g"), " ");
  return normalized.trim().replace(/\s+/g, " ");
}

function imageVendors(image: DroneImage): string[] {
  const own = vendorKey(image.vendor);
  return image.id.startsWith("ryze") ? [own ?? "ryze", "dji"] : own ? [own] : [];
}

type Candidate = { image: DroneImage; alias: string };

function candidatesFor(manifest: DroneImageManifest, vendor: string | null): Candidate[] {
  return manifest.images
    .filter((image) => vendor === null || imageVendors(image).includes(vendor))
    .flatMap((image) => [image.model, ...image.aliases].map((alias) => ({ image, alias: modelKey(alias, vendorKey(image.vendor)) })))
    .filter((candidate) => candidate.alias.length > 0);
}

function isPrefixMatch(key: string, alias: string): boolean {
  if (!key.startsWith(`${alias} `)) return false;
  const next = key.slice(alias.length + 1).split(" ")[0] ?? "";
  return !/^\d/.test(next);
}

export function isExactModel(image: DroneImage, identity: DroneIdentity): boolean {
  if (!identity.model) return false;
  const vendor = vendorKey(identity.vendor) ?? vendorFamily(identity.model);
  const key = modelKey(identity.model, vendor);
  const own = vendorKey(image.vendor);
  return [image.model, ...image.aliases].some((alias) => modelKey(alias, own) === key);
}

export function findDroneImage(manifest: DroneImageManifest | null, identity: DroneIdentity): DroneImage | null {
  if (!manifest || !identity.model) return null;
  const vendor = vendorKey(identity.vendor) ?? vendorFamily(identity.model);
  const key = modelKey(identity.model, vendor);
  if (!key) return null;
  const candidates = candidatesFor(manifest, vendor);
  const exact = candidates.find((candidate) => candidate.alias === key);
  if (exact) return exact.image;
  const prefix = candidates.filter((candidate) => isPrefixMatch(key, candidate.alias)).sort((a, b) => b.alias.length - a.alias.length)[0];
  return prefix?.image ?? null;
}

const FPV_SIGNATURES: readonly Signature[] = ["elrs", "crossfire", "analog-video"];
const FPV_PROTOCOLS = /fpv|walksnail|hdzero|elrs|crossfire|video-analogique/;
const TOY_PROTOCOLS = /wifi-jouet|tello|ardrone|bebop/;
const PRO_MODELS = /\b(matrice|m30|m300|m350|inspire|agras|flycart|dock|enterprise)\b/;
const FIXED_WING_MODELS = /\b(disco|ebee|wing|vtol|dragonfish|albatross|skywalker|talon)\b/;

export type CategoryHints = DroneIdentity & { signature?: Signature | null; protocolId?: string | null };

export function droneCategory(hints: CategoryHints, image: DroneImage | null): DroneCategory {
  if (image) return image.category;
  const model = hints.model ? normalizeName(hints.model) : "";
  if (FIXED_WING_MODELS.test(model)) return "aile-fixe";
  if (PRO_MODELS.test(model)) return "professionnel";
  const protocol = hints.protocolId ?? "";
  if (FPV_PROTOCOLS.test(protocol) || (hints.signature && FPV_SIGNATURES.includes(hints.signature))) return "fpv";
  if (TOY_PROTOCOLS.test(protocol)) return "grand-public";
  if (model || hints.vendor) return "pliable";
  return "inconnu";
}

export const CATEGORY_TEXT: Record<DroneCategory, string> = {
  pliable: "drone pliable grand public",
  fpv: "drone FPV",
  professionnel: "drone professionnel",
  "aile-fixe": "aile fixe",
  "grand-public": "petit drone grand public",
  inconnu: "type inconnu",
};

export function parseManifest(body: unknown): DroneImageManifest {
  const list = (body as { images?: unknown } | null)?.images;
  if (!Array.isArray(list)) return { images: [] };
  const images = list.filter((item): item is DroneImage => {
    const image = item as Partial<DroneImage> | null;
    return Boolean(image && typeof image.id === "string" && typeof image.model === "string" && typeof image.file === "string" && Array.isArray(image.aliases));
  });
  return { images };
}

let pending: Promise<DroneImageManifest | null> | null = null;
let loaded: DroneImageManifest | null = null;

export function droneManifest(): DroneImageManifest | null {
  return loaded;
}

export function loadDroneManifest(): Promise<DroneImageManifest | null> {
  if (!pending) {
    pending = fetch("/drones/manifest.json", { cache: "force-cache" })
      .then(async (response) => (response.ok ? parseManifest(await response.json()) : null))
      .catch(() => null)
      .then((manifest) => {
        loaded = manifest;
        if (!manifest) setTimeout(() => (pending = null), 30_000);
        return manifest;
      });
  }
  return pending;
}

export function imageUrl(image: DroneImage): string {
  return `/drones/${image.file}`;
}
