import { BANDS, bandOfFrequency, type Band } from "../../shared/bands.ts";
import type { DroneRecord, NodeState, OrderKind, OrderParams, OrderProgress, OrderState, OrderStatus, TrackState } from "../../shared/protocol.ts";

export type OrderSpec = { label: string; summary: string; fields: FieldSpec[] };

export type FieldUnit = "MHz" | "s" | "ms" | "Méch/s" | "texte" | "piste";

export type FieldSpec = { key: keyof OrderParams; label: string; unit: FieldUnit };

export const ORDER_SPECS: Record<OrderKind, OrderSpec> = {
  watchBand: {
    label: "Surveiller une bande",
    summary: "Balaye une plage de fréquences et remonte les détections.",
    fields: [
      { key: "lowHz", label: "Bas", unit: "MHz" },
      { key: "highHz", label: "Haut", unit: "MHz" },
      { key: "durationMs", label: "Durée", unit: "s" },
    ],
  },
  lockChannel: {
    label: "Rester sur un canal",
    summary: "Reste accordé sur une fréquence et envoie la courbe d'amplitude.",
    fields: [
      { key: "freqHz", label: "Fréquence", unit: "MHz" },
      { key: "durationMs", label: "Durée", unit: "s" },
    ],
  },
  followMac: {
    label: "Suivre une adresse MAC",
    summary: "Ne garde que les trames de cette adresse et remonte leur puissance.",
    fields: [
      { key: "mac", label: "Adresse MAC", unit: "texte" },
      { key: "durationMs", label: "Durée", unit: "s" },
    ],
  },
  captureIq: {
    label: "Enregistrer de l'I/Q",
    summary: "Enregistre un extrait I/Q sur le PC. Seul un résumé remonte.",
    fields: [
      { key: "centerHz", label: "Centre", unit: "MHz" },
      { key: "rateHz", label: "Débit", unit: "Méch/s" },
      { key: "durationMs", label: "Durée", unit: "ms" },
    ],
  },
  bearingSweep: {
    label: "Relèvement",
    summary: "Balaye en azimut avec l'antenne directive et renvoie le relèvement.",
    fields: [{ key: "trackId", label: "Piste", unit: "piste" }],
  },
  identify: {
    label: "Identifier",
    summary: "Compare la piste aux empreintes du catalogue et propose un protocole.",
    fields: [{ key: "trackId", label: "Piste", unit: "piste" }],
  },
  decodeDroneId: {
    label: "Décoder le DroneID",
    summary: "Tente de décoder la trame DroneID DJI autour de cette fréquence.",
    fields: [{ key: "centerHz", label: "Centre", unit: "MHz" }],
  },
};

const DEFAULT_BAND = BANDS.find((band) => band.bandId === "2400")!;

export type OrderContext = { drone: DroneRecord | null; track: TrackState | null };

function contextBand(context: OrderContext): Band {
  const freq = context.track?.freqHz ?? context.drone?.bandHz ?? null;
  return (freq ? bandOfFrequency(freq) : null) ?? DEFAULT_BAND;
}

function contextFreq(context: OrderContext): number {
  const freq = context.track?.freqHz ?? context.drone?.bandHz ?? null;
  if (freq) return freq;
  const band = contextBand(context);
  return Math.round((band.lowHz + band.highHz) / 2);
}

function contextMac(context: OrderContext): string | undefined {
  return context.drone?.identifiers.mac ?? context.track?.mac ?? undefined;
}

function contextTrackId(context: OrderContext): string | undefined {
  return context.track?.trackId ?? context.drone?.trackIds[0] ?? undefined;
}

export function suggestedParams(order: OrderKind, context: OrderContext): OrderParams {
  switch (order) {
    case "watchBand": {
      const band = contextBand(context);
      return { lowHz: band.lowHz, highHz: band.highHz, durationMs: 60_000 };
    }
    case "lockChannel":
      return { freqHz: contextFreq(context), durationMs: 30_000 };
    case "followMac": {
      const mac = contextMac(context);
      return { ...(mac ? { mac } : {}), durationMs: 60_000 };
    }
    case "captureIq":
      return { centerHz: contextFreq(context), rateHz: 20_000_000, durationMs: 500 };
    case "bearingSweep":
    case "identify": {
      const trackId = contextTrackId(context);
      return trackId ? { trackId } : {};
    }
    case "decodeDroneId":
      return { centerHz: contextFreq(context) };
  }
}

export function suggestedOrder(context: OrderContext): OrderKind {
  if (contextMac(context)) return "followMac";
  if (context.track || context.drone?.trackIds.length) return "lockChannel";
  return "watchBand";
}

export function toFieldValue(unit: FieldUnit, value: string | number | undefined): string {
  if (value === undefined || value === "") return "";
  if (typeof value === "string") return value;
  if (unit === "MHz") return String(Math.round(value / 1e3) / 1e3);
  if (unit === "s") return String(Math.round(value / 100) / 10);
  if (unit === "Méch/s") return String(value / 1e6);
  return String(value);
}

export function fromFieldValue(unit: FieldUnit, raw: string): string | number | undefined {
  const text = raw.trim();
  if (!text) return undefined;
  if (unit === "texte" || unit === "piste") return text;
  const number = Number(text.replace(",", "."));
  if (!Number.isFinite(number) || number < 0) return undefined;
  if (unit === "MHz") return Math.round(number * 1e6);
  if (unit === "s") return Math.round(number * 1000);
  if (unit === "Méch/s") return Math.round(number * 1e6);
  return Math.round(number);
}

export function missingFields(order: OrderKind, params: OrderParams): FieldSpec[] {
  return ORDER_SPECS[order].fields.filter((field) => params[field.key] === undefined);
}

export type Eligibility = { isCapable: boolean; reason: string | null };

export function knownOrders(node: NodeState): OrderKind[] {
  return node.caps?.orders ?? [];
}

export function eligibility(node: NodeState, order: OrderKind): Eligibility {
  if (!knownOrders(node).includes(order)) return { isCapable: false, reason: node.caps?.orders ? "ne sait pas faire cet ordre" : "n'annonce aucun ordre" };
  if (node.online === false) return { isCapable: false, reason: "hors ligne" };
  return { isCapable: true, reason: null };
}

export function orderableAgents(nodes: readonly NodeState[]): NodeState[] {
  return nodes.filter((node) => node.kind !== "ui");
}

export function capableAgents(nodes: readonly NodeState[], order: OrderKind): NodeState[] {
  return orderableAgents(nodes).filter((node) => eligibility(node, order).isCapable);
}

export type OrderPhase = "envoye" | "accepte" | "en-cours" | "termine" | "partiel" | "echoue" | "refuse";

export const PHASE_LABELS: Record<OrderPhase, string> = {
  envoye: "envoyé",
  accepte: "accepté",
  "en-cours": "en cours",
  termine: "terminé",
  partiel: "terminé en partie",
  echoue: "échoué",
  refuse: "refusé",
};

export const STATUS_LABELS: Record<OrderStatus, string> = {
  sent: "envoyé",
  accepted: "accepté",
  running: "en cours",
  done: "terminé",
  failed: "échoué",
  refused: "refusé",
};

const TERMINAL: readonly OrderStatus[] = ["done", "failed", "refused"];

export function isTerminal(status: OrderStatus): boolean {
  return TERMINAL.includes(status);
}

export function orderPhase(order: OrderState): OrderPhase {
  const statuses = order.perNode.map((progress) => progress.status);
  if (statuses.length === 0) return "envoye";
  if (statuses.every(isTerminal)) {
    if (statuses.every((status) => status === "done")) return "termine";
    if (statuses.every((status) => status === "refused")) return "refuse";
    return statuses.includes("done") ? "partiel" : "echoue";
  }
  if (statuses.includes("running")) return "en-cours";
  if (statuses.includes("accepted")) return "accepte";
  return "envoye";
}

export function isOrderOpen(order: OrderState): boolean {
  return order.perNode.length === 0 || order.perNode.some((progress) => !isTerminal(progress.status));
}

function nodeProgress(progress: OrderProgress): number {
  if (progress.status === "done") return 1;
  if (isTerminal(progress.status)) return 1;
  return Math.min(1, Math.max(0, progress.progress ?? 0));
}

export function orderProgress(order: OrderState): number {
  if (order.perNode.length === 0) return 0;
  return order.perNode.reduce((sum, progress) => sum + nodeProgress(progress), 0) / order.perNode.length;
}

export function runningOrderFor(orders: readonly OrderState[], nodeId: string): OrderState | null {
  return orders.find((order) => order.perNode.some((progress) => progress.nodeId === nodeId && !isTerminal(progress.status))) ?? null;
}
