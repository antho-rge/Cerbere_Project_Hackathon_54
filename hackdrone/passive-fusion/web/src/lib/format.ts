export const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

export function fmt(v: unknown, digits = 0): string {
  if (!isNum(v)) return "—";
  return v.toLocaleString("fr-FR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

/** Range in metres: one decimal under 10 m. */
export const fmtRange = (v: unknown): string => (isNum(v) ? fmt(v, v < 10 ? 1 : 0) : "—");

export const fmtMHz = (hz: unknown, digits = 1): string => (isNum(hz) ? fmt(hz / 1e6, digits) : "—");

/** Signed value with a real minus sign, never "−0,0". */
export function signed(v: unknown, digits = 1): string {
  if (!isNum(v)) return "—";
  const r = Number(v.toFixed(digits));
  return (r > 0 ? "+" : r < 0 ? "−" : "") + fmt(Math.abs(r), digits);
}

export const dbm = (v: unknown): string => (isNum(v) ? signed(v, 1).replace("+", "") + " dBm" : "—");

export function storeGet(k: string): string | null {
  try {
    return window.localStorage.getItem(k);
  } catch {
    return null;
  }
}

export function storeSet(k: string, v: string): void {
  try {
    window.localStorage.setItem(k, v);
  } catch {
    /* private window / blocked storage */
  }
}

export async function errorText(r: Response): Promise<string | null> {
  try {
    const j = await r.json();
    return typeof j?.error === "string" ? j.error : null;
  } catch {
    return null;
  }
}

export const VERDICT_TEXT: Record<string, { title: string; sub: string }> = {
  none: { title: "SECTEUR CLAIR", sub: "RAS — aucun émetteur suspect" },
  passive: { title: "CONTACT", sub: "drone détecté — écoute passive" },
  radar_only: { title: "CIBLE RADAR", sub: "cible mobile, non confirmée" },
  confirmed: { title: "MENACE CONFIRMÉE", sub: "drone — passif + radar" },
};

export const KINDS: Record<string, string> = { continuous: "continu", bursty: "salves" };
export const SIGNATURES: Record<string, string> = { dji_video: "Vidéo DJI", skydroid_video: "Vidéo Skydroid (Tundra ?)" };
export const BACKENDS: Record<string, string> = {
  rsa: "RSA306B",
  hackrf: "HackRF (repli)",
  sim: "simulateur",
  replay: "rejeu",
};
