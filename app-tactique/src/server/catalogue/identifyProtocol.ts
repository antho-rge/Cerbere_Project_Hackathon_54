import type { Signature } from "../../shared/protocol.ts";
import type { Catalogue, CatalogueSheet } from "./catalogue.ts";

export type ProtocolEvidence = {
  macs: string[];
  ssids: string[];
  labels: string[];
  uasIds: string[];
  transports: string[];
  signatures: Signature[];
  freqsHz: number[];
};

export type ProtocolMatch = { sheet: CatalogueSheet; score: number; isAmbiguous: boolean };

export const MIN_MATCH_SCORE = 3;

const POINTS = {
  maker: 3,
  oui: 1,
  ssid: 4,
  model: 3,
  specificSignature: 2,
  genericSignature: 1,
  band: 1,
  remoteIdTransport: 1,
  remoteIdSheetTransport: 2,
};

const REMOTE_ID_FAMILY = "remote-id";

const GENERIC_SIGNATURES: readonly Signature[] = ["wifi", "unknown"];

const UAS_ID_MAKERS: readonly { prefix: string; maker: string }[] = [{ prefix: "1581", maker: "DJI" }];

export function identifyProtocol(catalogue: Catalogue, evidence: ProtocolEvidence): ProtocolMatch | null {
  const makers = makersOf(catalogue, evidence);
  const scored = catalogue.sheets
    .map((sheet) => ({ sheet, score: scoreSheet(sheet, evidence, makers) }))
    .filter((candidate) => candidate.score >= MIN_MATCH_SCORE);
  if (scored.length === 0) return null;
  const best = scored.reduce((top, candidate) => (candidate.score > top.score ? candidate : top));
  const isAmbiguous = scored.some((candidate) => candidate !== best && candidate.score === best.score);
  return { ...best, isAmbiguous };
}

export function makersOf(catalogue: Catalogue, evidence: ProtocolEvidence): string[] {
  const ouis = evidence.macs.map(ouiOf);
  const fromOuis = catalogue.sheets.filter((sheet) => sheet.maker && sheet.ouis.some((oui) => ouis.includes(oui))).map((sheet) => sheet.maker);
  const fromUasIds = evidence.uasIds.map(makerOfUasId).filter((maker): maker is string => maker !== null);
  return [...new Set([...fromOuis, ...fromUasIds])];
}

export function scoreSheet(sheet: CatalogueSheet, evidence: ProtocolEvidence, makers: string[]): number {
  return (
    pointsIf(makers.some((maker) => sameMaker(sheet.maker, maker)), POINTS.maker) +
    pointsIf(evidence.macs.some((mac) => sheet.ouis.includes(ouiOf(mac))), POINTS.oui) +
    pointsIf(evidence.ssids.some((ssid) => sheet.ssidPatterns.some((pattern) => pattern.test(ssid))), POINTS.ssid) +
    pointsIf(evidence.labels.some((label) => matchesModel(sheet, label)), POINTS.model) +
    signaturePoints(sheet, evidence.signatures) +
    pointsIf(evidence.freqsHz.some((freqHz) => isInRanges(sheet, freqHz)), POINTS.band) +
    pointsIf(
      evidence.transports.some((transport) => sheet.remoteIdTransports.includes(normalizeTransport(transport))),
      sheet.family === REMOTE_ID_FAMILY ? POINTS.remoteIdSheetTransport : POINTS.remoteIdTransport,
    )
  );
}

function signaturePoints(sheet: CatalogueSheet, signatures: Signature[]): number {
  if (!sheet.signature || !signatures.includes(sheet.signature)) return 0;
  return GENERIC_SIGNATURES.includes(sheet.signature) ? POINTS.genericSignature : POINTS.specificSignature;
}

function matchesModel(sheet: CatalogueSheet, label: string): boolean {
  const needle = label.trim().toLowerCase();
  if (needle.length < 3) return false;
  return sheet.models.some((model) => {
    const candidate = model.toLowerCase();
    return candidate.includes(needle) || needle.includes(candidate);
  });
}

function isInRanges(sheet: CatalogueSheet, freqHz: number): boolean {
  const freqMhz = freqHz / 1e6;
  return sheet.rangesMhz.some(([lowMhz, highMhz]) => freqMhz >= lowMhz && freqMhz <= highMhz);
}

function sameMaker(sheetMaker: string, maker: string): boolean {
  if (!sheetMaker || !maker) return false;
  return sheetMaker === maker || sheetMaker.startsWith(`${maker} `) || maker.startsWith(`${sheetMaker} `);
}

function makerOfUasId(uasId: string): string | null {
  return UAS_ID_MAKERS.find((entry) => uasId.toUpperCase().startsWith(entry.prefix))?.maker ?? null;
}

function normalizeTransport(transport: string): string {
  const lower = transport.toLowerCase();
  return lower === "ble5" ? "ble5-lr" : lower;
}

export function ouiOf(mac: string): string {
  return mac.toUpperCase().split(":").slice(0, 3).join(":");
}

function pointsIf(condition: boolean, points: number): number {
  return condition ? points : 0;
}
