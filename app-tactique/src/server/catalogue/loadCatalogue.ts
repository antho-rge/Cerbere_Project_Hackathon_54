import { existsSync, readFileSync } from "node:fs";
import { parseCatalogue, type Catalogue } from "./catalogue.ts";
import { fallbackCatalogue } from "./fallbackCatalogue.ts";

export type CatalogueLoad = { catalogue: Catalogue; warning: string | null };

export function loadCatalogue(path: string): CatalogueLoad {
  if (!existsSync(path)) return { catalogue: fallbackCatalogue(), warning: `catalogue absent (${path}), catalogue de secours utilisé` };
  try {
    const parsed = parseCatalogue(JSON.parse(readFileSync(path, "utf8")), "fichier", path);
    if (parsed) return { catalogue: parsed, warning: null };
    return { catalogue: fallbackCatalogue(), warning: `catalogue invalide (${path}), catalogue de secours utilisé` };
  } catch (error) {
    return { catalogue: fallbackCatalogue(), warning: `catalogue illisible (${(error as Error).message}), catalogue de secours utilisé` };
  }
}

export function catalogueResponse(catalogue: Catalogue): Record<string, unknown> {
  return { ...catalogue.document, source: catalogue.source, chemin: catalogue.path };
}
