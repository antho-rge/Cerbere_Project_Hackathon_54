const MAX_ID_LENGTH = 40;
const FALLBACK_ID = "camera";

export function cameraIdFromName(name: string): string {
  const slug = name
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, MAX_ID_LENGTH)
    .replace(/-+$/g, "");
  return slug.length > 0 ? slug : FALLBACK_ID;
}

export function freeCameraId(base: string, isTaken: (cameraId: string) => boolean): string {
  if (!isTaken(base)) return base;
  for (let rank = 2; ; rank += 1) {
    const suffix = `-${rank}`;
    const candidate = `${base.slice(0, MAX_ID_LENGTH - suffix.length).replace(/-+$/g, "")}${suffix}`;
    if (!isTaken(candidate)) return candidate;
  }
}
