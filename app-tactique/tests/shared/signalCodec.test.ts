import { expect, test } from "bun:test";
import { MAX_CAPTURE_BYTES } from "../../src/shared/captureMessage.ts";
import { bytesToBase64, decodeClientMessage } from "../../src/shared/codec.ts";
import type { CaptureMessage, DetectionMessage, SpectrumMessage } from "../../src/shared/protocol.ts";
import { cleanAnalysis, isSaferAnalysis, signatureOfFamily } from "../../src/shared/signalAnalysis.ts";

const ANALYSIS = {
  t: 1765557000120,
  family: "dji_ocusync",
  label: "OFDM à 15 kHz, 18 MHz occupés : liaison vidéo de type DJI OcuSync",
  confidence: 0.7,
  modulation: "ofdm",
  occupiedBwHz: 18200000,
  subcarrierHz: 15000,
  symbolUs: 66.7,
  cpRatio: 0.07,
  dutyCycle: 0.93,
  burstMs: null,
  hopRateHz: "vite",
  paprDb: Number.NaN,
  evidence: ["corrélation du préfixe cyclique à 66,7 µs", "plateau plat de 18 MHz", ...Array.from({ length: 20 }, (_, index) => `indice ${index}`)],
  captureId: "iq-20261212-180501-5800MHz",
};

function decodeDetection(extra: Record<string, unknown>): DetectionMessage {
  const decoded = decodeClientMessage(
    JSON.stringify({ type: "detection", nodeId: "n", t: 1, freqHz: 5.8e9, bwHz: 1e7, rssiDb: -70, snrDb: 15, signature: "dji", confidence: 0.7, ...extra }),
  );
  if (!decoded.ok) throw new Error(decoded.reason);
  return decoded.message as DetectionMessage;
}

test("analyse du signal : famille avec tirets, champs bornés, grandeurs non mesurées à null", () => {
  const analysis = cleanAnalysis({ ...ANALYSIS, label: "x".repeat(500) })!;
  expect(analysis.family).toBe("dji-ocusync");
  expect(analysis.label).toHaveLength(160);
  expect(analysis.evidence).toHaveLength(8);
  expect(analysis.hopRateHz).toBeNull();
  expect(analysis.paprDb).toBeNull();
  expect(analysis.subcarrierHz).toBe(15000);
  expect(analysis.captureId).toBe("iq-20261212-180501-5800MHz");
  expect(cleanAnalysis({ ...ANALYSIS, captureId: "../etc/passwd" })!.captureId).toBeNull();
  expect(cleanAnalysis({ ...ANALYSIS, family: "radar" })).toBeNull();
  expect(cleanAnalysis({ ...ANALYSIS, t: "hier" })).toBeNull();
  expect(cleanAnalysis({ ...ANALYSIS, confidence: 4 })!.confidence).toBe(1);
});

test("famille vers signature, selon la table du protocole", () => {
  expect(signatureOfFamily("dji-ocusync")).toBe("dji");
  expect(signatureOfFamily("fhss-chirp")).toBe("elrs");
  expect(signatureOfFamily("analog-video")).toBe("analog-video");
  expect(signatureOfFamily("fhss-fsk")).toBe("unknown");
  expect(signatureOfFamily("ofdm")).toBe("unknown");
});

test("analyse la plus sûre : une moins sûre ne remplace pas une plus sûre récente", () => {
  const strong = cleanAnalysis({ ...ANALYSIS, confidence: 0.8 })!;
  const weak = cleanAnalysis({ ...ANALYSIS, confidence: 0.4, t: ANALYSIS.t + 5_000 })!;
  const weakLater = cleanAnalysis({ ...ANALYSIS, confidence: 0.4, t: ANALYSIS.t + 120_000 })!;
  expect(isSaferAnalysis(weak, strong, 60_000)).toBe(false);
  expect(isSaferAnalysis(weakLater, strong, 60_000)).toBe(true);
  expect(isSaferAnalysis(strong, null, 60_000)).toBe(true);
});

test("detection : champs de la partie B nettoyés sans rejeter le message", () => {
  const kept = decodeDetection({ analysis: ANALYSIS, rangeM: 150, rangeSigmaM: 90, rangeSource: "radar", radialSpeedMs: -4.2, radialSpeedSigmaMs: 1, emission: "continuous", isCalibrated: true });
  expect(kept.analysis!.family).toBe("dji-ocusync");
  expect(kept).toMatchObject({ rangeSource: "radar", radialSpeedMs: -4.2, radialSpeedSigmaMs: 1, emission: "continuous", isCalibrated: true });
  const cleaned = decodeDetection({ analysis: { family: "x" }, rangeM: "loin", rangeSource: "sonar", radialSpeedMs: 9_999, radialSpeedSigmaMs: -1, emission: "parfois", isCalibrated: "oui" });
  for (const field of ["analysis", "rangeM", "rangeSource", "radialSpeedMs", "radialSpeedSigmaMs", "emission", "isCalibrated"]) expect(field in cleaned).toBe(false);
});

function capture(patch: Partial<CaptureMessage> = {}): Record<string, unknown> {
  return {
    type: "capture",
    nodeId: "n-0b2d",
    t: 1765557000120,
    captureId: "iq-20261212-180501-5800MHz",
    centerHz: 5.8e9,
    rateHz: 2e7,
    format: "cs8",
    freqHz: 5.8e9,
    durationMs: 6,
    analysis: ANALYSIS,
    dataB64: bytesToBase64(new Uint8Array([1, 2, 3, 4, 5, 6])),
    ...patch,
  };
}

test("capture : extrait valide accepté, analyse nettoyée", () => {
  const decoded = decodeClientMessage(JSON.stringify(capture()));
  expect(decoded.ok).toBe(true);
  if (!decoded.ok || decoded.message.type !== "capture") return;
  expect(decoded.message.analysis!.family).toBe("dji-ocusync");
  expect(decoded.message.freqHz).toBe(5.8e9);
});

test("capture : identifiant, format, base64 et taille contrôlés", () => {
  const reasons = [
    capture({ captureId: "../../etc" }),
    capture({ captureId: "x".repeat(81) }),
    capture({ format: "cf32" as never }),
    capture({ centerHz: -1 }),
    capture({ dataB64: "pas du base64 !" }),
    capture({ dataB64: bytesToBase64(new Uint8Array(MAX_CAPTURE_BYTES + 3)) }),
  ].map((message) => decodeClientMessage(JSON.stringify(message)));
  expect(reasons.every((result) => !result.ok)).toBe(true);
  expect(reasons.map((result) => (result.ok ? "" : result.reason))).toEqual([
    "capture.captureId",
    "capture.captureId",
    "capture.format",
    "capture.centerHz",
    "capture.dataB64",
    "capture.dataB64 (plus de 1 Mio)",
  ]);
  expect(decodeClientMessage(JSON.stringify(capture({ dataB64: bytesToBase64(new Uint8Array(MAX_CAPTURE_BYTES)) }))).ok).toBe(true);
});

test("spectre continu : 1 024 cases au plus, 16 marques au plus, bande nettoyée", () => {
  const base = { type: "spectrum", nodeId: "n", t: 1, centerHz: 5.8e9, spanHz: 4e7 };
  const tooWide = decodeClientMessage(JSON.stringify({ ...base, binsDb: new Array(1025).fill(-90) }));
  expect(tooWide.ok).toBe(false);
  const marks = Array.from({ length: 20 }, (_, index) => ({ freqHz: 5.7e9 + index * 1e6, bwHz: 1e6, label: index === 0 ? "dji" : null }));
  const decoded = decodeClientMessage(JSON.stringify({ ...base, binsDb: new Array(1024).fill(-90), band: "5g8", marks: [{ freqHz: "x", bwHz: 1 }, ...marks] }));
  expect(decoded.ok).toBe(true);
  const message = (decoded as { message: SpectrumMessage }).message;
  expect(message.band).toBe("5g8");
  expect(message.marks).toHaveLength(16);
  expect(message.marks![0]).toEqual({ freqHz: 5.7e9, bwHz: 1e6, label: "dji" });
  const badBand = decodeClientMessage(JSON.stringify({ ...base, binsDb: [-90], band: "<script>" }));
  expect(badBand.ok && !("band" in badBand.message)).toBe(true);
});
