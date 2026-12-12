export type DroneIdentity = { vendor: string | null; model: string | null };

const UNKNOWN_WORDS = new Set(["inconnu", "unknown"]);

export function meaningful(value: string | null | undefined): string | null {
  const trimmed = value?.trim() ?? "";
  return trimmed.length > 0 && !UNKNOWN_WORDS.has(trimmed.toLowerCase()) ? trimmed : null;
}

export function mergeIdentity(primary: DroneIdentity | null, fallback: DroneIdentity | null): DroneIdentity | null {
  const vendor = meaningful(primary?.vendor) ?? meaningful(fallback?.vendor);
  const isSameVendor = !meaningful(primary?.vendor) || sameText(primary?.vendor, fallback?.vendor);
  const model = meaningful(primary?.model) ?? (isSameVendor ? meaningful(fallback?.model) : null);
  return vendor || model ? { vendor, model } : null;
}

export function identityLabel(identity: DroneIdentity | null): string | null {
  const vendor = meaningful(identity?.vendor);
  const model = meaningful(identity?.model);
  if (!model) return vendor;
  if (!vendor || model.toLowerCase().startsWith(vendor.toLowerCase())) return model;
  return `${vendor} ${model}`;
}

function sameText(a: string | null | undefined, b: string | null | undefined): boolean {
  return (a ?? "").trim().toLowerCase() === (b ?? "").trim().toLowerCase();
}
