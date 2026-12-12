import { apiFetch } from "../state/token.ts";

type ServerInfo = { publicUrl?: string | null; lanUrl?: string | null; localUrl?: string | null };

export async function serverBaseUrl(fallback: string | null): Promise<string> {
  try {
    const response = await apiFetch("/api/info", { cache: "no-store" });
    if (response.ok) {
      const info = (await response.json()) as ServerInfo;
      const base = info.publicUrl ?? info.lanUrl ?? null;
      if (base) return base;
    }
  } catch {
    return fallback ?? location.origin;
  }
  return fallback ?? location.origin;
}
