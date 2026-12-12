import { formatMhz } from "../../shared/bands.ts";
import type { OrderParams, OrderProgress, OrderResult, OrderState } from "../../shared/protocol.ts";
import type { Connection } from "../net/connection.ts";
import type { AppState, AppStore } from "../state/appState.ts";
import { isOrderOpen, ORDER_SPECS, orderPhase, orderProgress, PHASE_LABELS, STATUS_LABELS } from "../state/orderModel.ts";
import { h } from "./dom.ts";
import { formatStamp } from "./format.ts";

export function paramsText(params: OrderParams): string {
  const parts: string[] = [];
  if (params.lowHz !== undefined && params.highHz !== undefined) parts.push(`${formatMhz(params.lowHz)} à ${formatMhz(params.highHz)}`);
  if (params.freqHz !== undefined) parts.push(formatMhz(params.freqHz));
  if (params.centerHz !== undefined) parts.push(`centre ${formatMhz(params.centerHz)}`);
  if (params.rateHz !== undefined) parts.push(`${(params.rateHz / 1e6).toString().replace(".", ",")} Méch/s`);
  if (params.mac) parts.push(params.mac);
  if (params.trackId) parts.push(`piste ${params.trackId}`);
  if (params.durationMs !== undefined) parts.push(params.durationMs >= 1000 ? `${(params.durationMs / 1000).toString().replace(".", ",")} s` : `${params.durationMs} ms`);
  return parts.join(", ");
}

function resultText(result: OrderResult | null): string {
  if (!result) return "";
  return Object.entries(result)
    .map(([key, value]) => `${key} ${value === null ? "--" : String(value)}`)
    .join(", ");
}

function progressBar(fraction: number, label: string): HTMLElement {
  const percent = Math.round(fraction * 100);
  return h("span", { class: "jauge", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": percent, "aria-label": label }, h("i", { style: `width:${percent}%` }));
}

function nodeLine(progress: OrderProgress, names: Map<string, string>): HTMLElement {
  const detail = progress.status === "refused" || progress.status === "failed" ? progress.reason ?? "sans raison donnée" : resultText(progress.result);
  return h(
    "li",
    { "data-statut": progress.status },
    h("b", {}, names.get(progress.nodeId) ?? progress.nodeId),
    h("span", { class: "statut" }, STATUS_LABELS[progress.status]),
    progress.status === "running" ? progressBar(progress.progress ?? 0, `Progression sur ${names.get(progress.nodeId) ?? progress.nodeId}`) : h("span"),
    detail ? h("small", { class: progress.status === "done" ? "resultat mono" : "raison" }, detail) : null,
  );
}

function orderItem(order: OrderState, state: AppState, connection: Connection): HTMLElement {
  const names = new Map((state.server?.nodes ?? []).map((node) => [node.nodeId, node.name]));
  const phase = orderPhase(order);
  const isOpen = isOrderOpen(order);
  const cancel = h("button", { type: "button", class: "danger discret" }, "Annuler");
  cancel.addEventListener("click", () => {
    const isSent = connection.control({ action: "cancelOrder", orderId: order.orderId });
    cancel.textContent = isSent ? "Annulation envoyée" : "Liaison coupée";
    cancel.disabled = true;
  });
  return h(
    "li",
    { class: "ordre", "data-phase": phase },
    h(
      "div",
      { class: "ordre-titre" },
      h("b", {}, ORDER_SPECS[order.order].label),
      h("span", { class: "phase" }, PHASE_LABELS[phase]),
      isOpen ? cancel : null,
    ),
    h("p", { class: "mono ordre-meta" }, `${order.orderId}  ${formatStamp(order.issuedT, state.server?.t)}  ${paramsText(order.params)}`),
    isOpen ? progressBar(orderProgress(order), `Progression de ${order.orderId}`) : null,
    order.perNode.length > 0 ? h("ul", { class: "par-agent" }, ...order.perNode.map((progress) => nodeLine(progress, names))) : h("p", { class: "aide" }, "En attente de réponse des agents."),
  );
}

export function orderList(store: AppStore, connection: Connection): HTMLElement {
  const list = h("ol", { class: "ordres" });
  const empty = h("p", { class: "vide" });
  const root = h("section", { class: "ordres-liste", "aria-label": "Ordres lancés" }, h("h2", {}, "Ordres lancés"), list, empty);
  let lastKey = "";
  const render = (state: AppState) => {
    const orders = [...(state.server?.orders ?? [])].sort((a, b) => b.issuedT - a.issuedT);
    const key = JSON.stringify(orders);
    if (key === lastKey) return;
    lastKey = key;
    empty.hidden = orders.length > 0;
    empty.textContent =
      state.server && !state.server.orders
        ? "Le serveur ne suit pas encore les ordres. La liste apparaîtra ici dès qu'il les renverra."
        : "Aucun ordre lancé. Choisis un ordre et des agents, puis lance-le.";
    list.replaceChildren(...orders.map((order) => orderItem(order, state, connection)));
  };
  store.subscribe((state, previous) => {
    if (state.server !== previous.server) render(state);
  });
  render(store.get());
  return root;
}
