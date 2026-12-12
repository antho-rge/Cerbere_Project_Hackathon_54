import { apiFetch } from "./token.ts";

export type CatalogueDecodable = { quoi: string; outil?: string; verification?: string; url?: string };

export type CatalogueWeakness = {
  titre: string;
  resume?: string;
  versions?: string;
  consequence?: string;
  corrige?: string;
  annee?: number;
  source?: string;
  verification?: string;
};

export type CatalogueEntry = {
  id: string;
  nom: string;
  constructeur?: string;
  modeles?: string[];
  statut?: { etat?: string; depuis?: number; description?: string };
  decodable?: CatalogueDecodable[];
  chiffrement?: string;
  faiblesses?: CatalogueWeakness[];
};

export type CatalogueLoad = { state: "chargement" } | { state: "pret"; entries: Map<string, CatalogueEntry> } | { state: "indisponible"; reason: string };

export function parseCatalogue(body: unknown): Map<string, CatalogueEntry> {
  const list = Array.isArray(body) ? body : (body as { fiches?: unknown } | null)?.fiches;
  if (!Array.isArray(list)) throw new Error("forme inattendue");
  const entries = new Map<string, CatalogueEntry>();
  for (const item of list) {
    const entry = item as Partial<CatalogueEntry> | null;
    if (entry && typeof entry.id === "string" && typeof entry.nom === "string") entries.set(entry.id, entry as CatalogueEntry);
  }
  return entries;
}

export const STATUS_TEXT: Record<string, string> = { actuel: "actuel", ancien: "ancien", "abandonné": "abandonné" };

let pending: Promise<CatalogueLoad> | null = null;

export function loadCatalogue(): Promise<CatalogueLoad> {
  if (!pending) {
    pending = apiFetch("/api/catalogue", { cache: "no-store" })
      .then(async (response): Promise<CatalogueLoad> => {
        if (response.status === 401 || response.status === 403) return { state: "indisponible", reason: "accès refusé (jeton)" };
        if (!response.ok) return { state: "indisponible", reason: `le serveur répond ${response.status}` };
        return { state: "pret", entries: parseCatalogue(await response.json()) };
      })
      .catch((error: unknown): CatalogueLoad => ({ state: "indisponible", reason: error instanceof Error ? error.message : "réseau" }));
    void pending.then((result) => {
      if (result.state === "indisponible") setTimeout(() => (pending = null), 15_000);
    });
  }
  return pending;
}
