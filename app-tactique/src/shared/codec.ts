import {
  AGENT_CLASSES,
  DETECTION_SOURCES,
  IQ_FORMATS,
  NODE_KINDS,
  ORDER_STATUSES,
  SIGNATURES,
  type ClientMessage,
  type ServerMessage,
} from "./protocol.ts";
import { checkCameraId, checkCameraInput } from "./cameraInput.ts";
import { checkCapture } from "./captureMessage.ts";
import { cleanDetection } from "./detectionExtras.ts";
import { cleanSightings } from "./sightings.ts";
import { checkSpectrum } from "./spectrumMessage.ts";

export type DecodeResult<T> = { ok: true; message: T } | { ok: false; reason: string };

type OptionalChoice = { optional: readonly string[] };

type FieldRule =
  | "string"
  | "number"
  | "numberArray"
  | "object"
  | "optionalNumber"
  | "optionalString"
  | "optionalObject"
  | readonly string[]
  | OptionalChoice;

type Schema = Record<string, FieldRule>;

const CLIENT_SCHEMAS: Record<ClientMessage["type"], Schema> = {
  hello: {
    nodeId: "string",
    name: "string",
    kind: NODE_KINDS,
    pairedWith: "optionalString",
    caps: "optionalObject",
    agentClass: { optional: AGENT_CLASSES },
    token: "optionalString",
  },
  ping: { t0: "number" },
  pose: {
    nodeId: "string",
    t: "number",
    lat: "number",
    lon: "number",
    altM: "optionalNumber",
    accM: "optionalNumber",
    headingDeg: "optionalNumber",
    pitchDeg: "optionalNumber",
    rollDeg: "optionalNumber",
    headingAccDeg: "optionalNumber",
    aimAzimuthDeg: "optionalNumber",
  },
  spectrum: { nodeId: "string", t: "number", centerHz: "number", spanHz: "number", binsDb: "numberArray", noiseFloorDb: "optionalNumber" },
  detection: {
    nodeId: "string",
    t: "number",
    freqHz: "number",
    bwHz: "number",
    rssiDb: "number",
    snrDb: "number",
    signature: SIGNATURES,
    confidence: "number",
    source: { optional: DETECTION_SOURCES },
    mac: "optionalString",
    ssid: "optionalString",
    uasId: "optionalString",
    vendor: "optionalString",
    model: "optionalString",
    transport: "optionalString",
  },
  amplitude: {
    nodeId: "string",
    t0: "number",
    dtMs: "number",
    freqHz: "number",
    bwHz: "number",
    samplesDb: "numberArray",
    noiseFloorDb: "optionalNumber",
  },
  iq: { nodeId: "string", t0: "number", centerHz: "number", rateHz: "number", format: IQ_FORMATS, dataB64: "string" },
  bearing: { nodeId: "string", t: "number", freqHz: "number", azimuthDeg: "number", sigmaDeg: "number", method: ["sweep", "antenna"] },
  clock: { nodeId: "string", offsetMs: "number", delayMs: "number" },
  remoteid: {
    nodeId: "string",
    t: "number",
    transport: "string",
    rssiDb: "number",
    mac: "optionalString",
    uasId: "optionalString",
    drone: "optionalObject",
    pilot: "optionalObject",
  },
  orderStatus: { orderId: "string", nodeId: "string", status: ORDER_STATUSES, progress: "optionalNumber", result: "optionalObject", reason: "optionalString" },
  sightings: { nodeId: "string", t: "number" },
  capture: { nodeId: "string", t: "number", captureId: "string", dataB64: "string" },
  control: { command: "object" },
};

export function decodeClientMessage(raw: string): DecodeResult<ClientMessage> {
  const parsed = parseJson(raw);
  if (!isRecord(parsed)) return { ok: false, reason: "message JSON objet attendu" };
  const type = parsed.type;
  if (typeof type !== "string" || !(type in CLIENT_SCHEMAS)) return { ok: false, reason: `type inconnu: ${String(type)}` };
  const schema = CLIENT_SCHEMAS[type as ClientMessage["type"]];
  const failure = findSchemaViolation(parsed, schema);
  if (failure) return { ok: false, reason: `${type}.${failure}` };
  if (type === "control" && !isRecord(parsed.command)) return { ok: false, reason: "control.command" };
  if (type === "control" && typeof (parsed.command as Record<string, unknown>).action !== "string") {
    return { ok: false, reason: "control.command.action" };
  }
  if (type === "control") return checkControl(parsed);
  if (type === "sightings") return { ok: true, message: cleanSightings(parsed) };
  if (type === "detection") return { ok: true, message: cleanDetection(parsed) };
  if (type === "capture") return checkCapture(parsed);
  if (type === "spectrum") return checkSpectrum(parsed);
  return { ok: true, message: parsed as unknown as ClientMessage };
}

export function decodeServerMessage(raw: string): DecodeResult<ServerMessage> {
  const parsed = parseJson(raw);
  if (!isRecord(parsed) || typeof parsed.type !== "string") return { ok: false, reason: "message serveur invalide" };
  return { ok: true, message: parsed as unknown as ServerMessage };
}

export function encodeMessage(message: ClientMessage | ServerMessage): string {
  return JSON.stringify(message);
}

function checkControl(parsed: Record<string, unknown>): DecodeResult<ClientMessage> {
  const command = parsed.command as Record<string, unknown>;
  if (command.action === "setCamera") {
    const checked = checkCameraInput(command.camera);
    if (!checked.ok) return { ok: false, reason: `control.command.camera : ${checked.reason}` };
    return { ok: true, message: { type: "control", command: { action: "setCamera", camera: checked.input } } };
  }
  if (command.action === "removeCamera") {
    const cameraId = checkCameraId(command.cameraId);
    if (!cameraId) return { ok: false, reason: "control.command.cameraId" };
    return { ok: true, message: { type: "control", command: { action: "removeCamera", cameraId } } };
  }
  return { ok: true, message: parsed as unknown as ClientMessage };
}

function findSchemaViolation(value: Record<string, unknown>, schema: Schema): string | null {
  for (const [field, rule] of Object.entries(schema)) {
    if (!satisfiesRule(value[field], rule)) return field;
  }
  return null;
}

function satisfiesRule(value: unknown, rule: FieldRule): boolean {
  if (Array.isArray(rule)) return typeof value === "string" && rule.includes(value);
  if (typeof rule === "object" && "optional" in rule) {
    return value === undefined || value === null || (typeof value === "string" && rule.optional.includes(value));
  }
  switch (rule) {
    case "string":
      return typeof value === "string" && value.length > 0;
    case "number":
      return isFiniteNumber(value);
    case "numberArray":
      return Array.isArray(value) && value.every(isFiniteNumber);
    case "object":
      return isRecord(value);
    case "optionalNumber":
      return value === undefined || value === null || isFiniteNumber(value);
    case "optionalString":
      return value === undefined || value === null || typeof value === "string";
    case "optionalObject":
      return value === undefined || value === null || isRecord(value);
  }
  return false;
}

function parseJson(raw: string): unknown {
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

export function bytesToBase64(bytes: Uint8Array): string {
  let binary = "";
  const chunk = 0x8000;
  for (let index = 0; index < bytes.length; index += chunk) {
    binary += String.fromCharCode(...bytes.subarray(index, index + chunk));
  }
  return btoa(binary);
}

export function base64ToBytes(encoded: string): Uint8Array {
  const binary = atob(encoded);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return bytes;
}
