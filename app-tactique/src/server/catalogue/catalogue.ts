import { SIGNATURES, type Signature } from "../../shared/protocol.ts";

export type CatalogueSource = "fichier" | "secours";

export type FrequencyRangeMhz = [number, number];

export type CatalogueSheet = {
  id: string;
  name: string;
  maker: string;
  family: string;
  signature: Signature | null;
  models: string[];
  rangesMhz: FrequencyRangeMhz[];
  ouis: string[];
  ssidPatterns: RegExp[];
  remoteIdTransports: string[];
  weaknessCount: number;
};

export type Catalogue = {
  source: CatalogueSource;
  path: string | null;
  sheets: CatalogueSheet[];
  document: Record<string, unknown>;
  unknownId: string | null;
};

export const UNKNOWN_SHEET_ID = "inconnu";

export function parseCatalogue(document: unknown, source: CatalogueSource, path: string | null): Catalogue | null {
  if (!isRecord(document) || !Array.isArray(document.fiches)) return null;
  const sheets = document.fiches.map(parseSheet).filter((sheet): sheet is CatalogueSheet => sheet !== null);
  if (sheets.length === 0) return null;
  const unknownId = sheets.some((sheet) => sheet.id === UNKNOWN_SHEET_ID) ? UNKNOWN_SHEET_ID : null;
  return { source, path, sheets, document, unknownId };
}

function parseSheet(raw: unknown): CatalogueSheet | null {
  if (!isRecord(raw) || typeof raw.id !== "string" || raw.id.length === 0 || typeof raw.nom !== "string") return null;
  const prints = isRecord(raw.empreintes) ? raw.empreintes : {};
  const wifi = isRecord(prints.wifi) ? prints.wifi : {};
  const remoteId = isRecord(prints.remoteId) ? prints.remoteId : {};
  const sdrPrints = Array.isArray(prints.sdr) ? prints.sdr.filter(isRecord) : [];
  const bands = Array.isArray(raw.bandes) ? raw.bandes.filter(isRecord) : [];
  return {
    id: raw.id,
    name: raw.nom,
    maker: typeof raw.constructeur === "string" ? raw.constructeur : "",
    family: typeof raw.famille === "string" ? raw.famille : "",
    signature: isSignature(raw.signature) ? raw.signature : null,
    models: strings(raw.modeles),
    rangesMhz: [
      ...sdrPrints.flatMap((print) => (Array.isArray(print.bandesMHz) ? print.bandesMHz.filter(isRange) : [])),
      ...bands.map((band) => [band.basMHz, band.hautMHz]).filter(isRange),
    ],
    ouis: strings(wifi.ouis).map((oui) => oui.toUpperCase()),
    ssidPatterns: strings(wifi.ssidMotifs).flatMap(compilePattern),
    remoteIdTransports: strings(remoteId.transports),
    weaknessCount: Array.isArray(raw.faiblesses) ? raw.faiblesses.length : 0,
  };
}

function compilePattern(pattern: string): RegExp[] {
  try {
    return [new RegExp(pattern)];
  } catch {
    return [];
  }
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
}

function isRange(value: unknown): value is FrequencyRangeMhz {
  return Array.isArray(value) && value.length === 2 && value.every((item) => typeof item === "number" && Number.isFinite(item));
}

function isSignature(value: unknown): value is Signature {
  return typeof value === "string" && (SIGNATURES as readonly string[]).includes(value);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
