import type { OrderKind, OrderProgress, OrderResult, OrderState, OrderStatus, OrderStatusMessage, TrackState } from "../../shared/protocol.ts";
import type { EventLog } from "../events.ts";
import type { NodeRegistry } from "../registry.ts";
import { checkOrderParams, isOrderKind } from "./orderParams.ts";

export const ORDER_HISTORY = 50;
export const EXPIRY_GRACE_MS = 20_000;
const MAX_TARGETS = 20;
const MAX_RESULT_KEYS = 20;
const MAX_RESULT_TEXT = 200;
const TERMINAL: readonly OrderStatus[] = ["done", "failed", "refused"];

export type OrderRequest = { nodeIds: unknown; order: unknown; params: unknown };

export type IssueResult = { ok: true; orderId: string } | { ok: false; reason: string };

export const ORDER_LABELS: Record<OrderKind, string> = {
  watchBand: "surveiller une bande",
  lockChannel: "rester sur un canal",
  followMac: "suivre une adresse MAC",
  captureIq: "capturer de l'I/Q",
  bearingSweep: "relèvement par balayage",
  identify: "identifier",
  decodeDroneId: "décoder le DroneID",
};

export class OrderBook {
  private readonly registry: NodeRegistry;
  private readonly events: EventLog;
  private readonly now: () => number;
  private orders: OrderState[] = [];
  private counter = 0;

  constructor(registry: NodeRegistry, events: EventLog, now: () => number) {
    this.registry = registry;
    this.events = events;
    this.now = now;
  }

  issue(request: OrderRequest, issuedBy: string | null, findTrack: (trackId: string) => TrackState | undefined): IssueResult {
    if (!isOrderKind(request.order)) return { ok: false, reason: "ordre inconnu" };
    const nodeIds = targetsOf(request.nodeIds);
    if (nodeIds.length === 0) return { ok: false, reason: "nodeIds attendu (liste d'agents)" };
    const check = checkOrderParams(request.order, request.params, findTrack);
    if (!check.ok) return { ok: false, reason: `${request.order} : ${check.reason}` };
    const now = this.now();
    this.counter += 1;
    const order: OrderState = {
      orderId: `o-${this.counter}`,
      order: request.order,
      params: check.params,
      issuedBy,
      issuedT: now,
      perNode: [],
      expiresT: now + (check.params.durationMs ?? 0) + EXPIRY_GRACE_MS,
    };
    order.perNode = nodeIds.map((nodeId) => this.dispatch(order, nodeId, now));
    this.orders = [...this.orders, order].slice(-ORDER_HISTORY);
    const sentCount = order.perNode.filter((progress) => progress.status === "sent").length;
    this.events.add("info", `Ordre ${order.orderId} « ${ORDER_LABELS[order.order]} » envoyé à ${sentCount} agent(s) sur ${nodeIds.length}`);
    return { ok: true, orderId: order.orderId };
  }

  onStatus(message: OrderStatusMessage): boolean {
    const order = this.orders.find((candidate) => candidate.orderId === message.orderId);
    const progress = order?.perNode.find((candidate) => candidate.nodeId === message.nodeId);
    if (!order || !progress || TERMINAL.includes(progress.status)) return false;
    progress.status = message.status;
    progress.progress = typeof message.progress === "number" ? clamp01(message.progress) : progress.progress;
    progress.result = message.result ? sanitizeResult(message.result) : progress.result;
    progress.reason = message.reason ?? progress.reason;
    progress.updatedT = this.now();
    if (TERMINAL.includes(message.status)) this.announceEnd(order, progress);
    return true;
  }

  cancel(orderId: string): boolean {
    const order = this.orders.find((candidate) => candidate.orderId === orderId);
    if (!order) return false;
    const now = this.now();
    for (const progress of order.perNode.filter(isPending)) {
      this.registry.sendTo(progress.nodeId, { type: "orderCancel", orderId });
      finish(progress, "failed", "annulé par l'opérateur", now);
    }
    order.isCancelled = true;
    this.events.add("info", `Ordre ${orderId} annulé`);
    return true;
  }

  tick(): void {
    const now = this.now();
    for (const order of this.orders) {
      if (order.expiresT === undefined || now < order.expiresT) continue;
      const pending = order.perNode.filter(isPending);
      for (const progress of pending) finish(progress, "failed", "expiré : aucune fin reçue de l'agent", now);
      if (pending.length > 0) this.events.add("warning", `Ordre ${order.orderId} expiré pour ${pending.length} agent(s)`);
    }
  }

  state(): OrderState[] {
    return this.orders.map((order) => ({ ...order, params: { ...order.params }, perNode: order.perNode.map((progress) => ({ ...progress })) }));
  }

  private dispatch(order: OrderState, nodeId: string, now: number): OrderProgress {
    const record = this.registry.get(nodeId);
    const refusal = !record ? "agent inconnu" : !record.isOnline || !record.link ? "agent hors ligne" : !record.caps.orders?.includes(order.order) ? `l'agent ne sait pas « ${ORDER_LABELS[order.order]} »` : null;
    if (refusal) return { nodeId, status: "refused", progress: null, result: null, reason: refusal, updatedT: now };
    record!.link!.send({ type: "order", orderId: order.orderId, order: order.order, params: order.params, issuedBy: order.issuedBy, t: now });
    return { nodeId, status: "sent", progress: 0, result: null, reason: null, updatedT: now };
  }

  private announceEnd(order: OrderState, progress: OrderProgress): void {
    const name = this.registry.get(progress.nodeId)?.name ?? progress.nodeId;
    if (progress.status === "done") {
      this.events.add("info", `Ordre ${order.orderId} terminé par ${name}${progress.result ? ` : ${summarize(progress.result)}` : ""}`);
      return;
    }
    this.events.add("warning", `Ordre ${order.orderId} ${progress.status === "refused" ? "refusé" : "échoué"} par ${name}${progress.reason ? ` : ${progress.reason}` : ""}`);
  }
}

function targetsOf(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return [...new Set(value.filter((item): item is string => typeof item === "string" && item.length > 0))].slice(0, MAX_TARGETS);
}

function isPending(progress: OrderProgress): boolean {
  return !TERMINAL.includes(progress.status);
}

function finish(progress: OrderProgress, status: OrderStatus, reason: string, now: number): void {
  progress.status = status;
  progress.reason = reason;
  progress.updatedT = now;
}

function sanitizeResult(result: OrderResult): OrderResult {
  const entries = Object.entries(result)
    .filter(([, value]) => value === null || ["string", "number", "boolean"].includes(typeof value))
    .slice(0, MAX_RESULT_KEYS)
    .map(([key, value]) => [key, typeof value === "string" ? value.slice(0, MAX_RESULT_TEXT) : value]);
  return Object.fromEntries(entries) as OrderResult;
}

function summarize(result: OrderResult): string {
  return Object.entries(result)
    .slice(0, 4)
    .map(([key, value]) => `${key} ${value}`)
    .join(", ");
}

function clamp01(value: number): number {
  return Math.min(1, Math.max(0, value));
}
