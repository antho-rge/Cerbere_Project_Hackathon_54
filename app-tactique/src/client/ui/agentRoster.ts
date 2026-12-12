import { formatMhz } from "../../shared/bands.ts";
import type { AgentClass, NodeState, OrderState } from "../../shared/protocol.ts";
import { captureOf, classOf, CLASS_LABELS, CLASS_ORDER, POSE_ONLY_LABEL } from "../state/agentClasses.ts";
import type { AppState, AppStore } from "../state/appState.ts";
import { knownOrders, ORDER_SPECS, orderProgress, runningOrderFor } from "../state/orderModel.ts";
import { isRadioStation } from "../state/capturePoint.ts";
import { capturePointControls, capturePointLine, type CapturePointActions } from "./capturePointDetail.ts";
import { h } from "./dom.ts";
import { formatAge, formatDb, formatDistance, freshnessOf, isLongLost, MODE_LABELS, signalBars } from "./format.ts";
import { classSymbol } from "./symbols.ts";

type GroupKey = AgentClass | "pose";

const GROUP_ORDER: readonly GroupKey[] = [...CLASS_ORDER.filter((item) => item !== "sdr-narrow"), "pose", "sdr-narrow", "ui"];
const GROUP_LABELS: Record<GroupKey, string> = { ...CLASS_LABELS, ui: "Écrans de carte", pose: POSE_ONLY_LABEL };
const FRESHNESS_TEXT = { frais: "en ligne", tiede: "en retard", perdu: "perdu" } as const;

export type RosterActions = CapturePointActions & {
  focus: (node: NodeState) => void;
  launchTask: (node: NodeState) => void;
};

function groupOf(node: NodeState): GroupKey {
  return classOf(node) ?? "pose";
}

export function captureLine(node: NodeState, group: GroupKey): string {
  if (group === "ui") return "Affiche la carte, ne capte rien";
  if (group === "pose") return node.pairedWith ? `Donne position et cap à ${node.pairedWith}` : "Donne position et cap";
  const capture = captureOf(node, group);
  const radios = capture.radios.join(", ") || "aucune radio";
  const bands = capture.bands.join(" et ") || "bande inconnue";
  return `${radios}, ${bands}, Remote ID ${capture.hasRemoteId ? "oui" : "non"}${capture.isAssumed ? " (supposé)" : ""}`;
}

function currentWork(node: NodeState, order: OrderState | null): HTMLElement {
  const radio = node.taskCenterHz ? `${MODE_LABELS[node.mode]} ${formatMhz(node.taskCenterHz)}` : MODE_LABELS[node.mode];
  if (!order) return h("td", { class: "travail" }, h("span", { class: `mode mode-${node.mode}` }, radio));
  const percent = Math.round(orderProgress({ ...order, perNode: order.perNode.filter((item) => item.nodeId === node.nodeId) }) * 100);
  return h(
    "td",
    { class: "travail" },
    h("b", { class: "ordre-en-cours" }, ORDER_SPECS[order.order].label),
    h("small", { class: "mono" }, `${order.orderId}  ${percent} %`),
    h("span", { class: `mode mode-${node.mode}` }, radio),
  );
}

function agentRow(node: NodeState, group: GroupKey, state: AppState, actions: RosterActions): HTMLElement {
  const freshness = freshnessOf(node);
  const isScreen = group === "ui";
  const orders = knownOrders(node);
  const running = runningOrderFor(state.server?.orders ?? [], node.nodeId);
  const isSelected = node.nodeId === state.selectedNodeId;
  const isStation = isRadioStation(node);
  const launch = h("button", { type: "button", disabled: orders.length === 0 }, "Lancer une tâche");
  launch.addEventListener("click", (event) => {
    event.stopPropagation();
    actions.launchTask(node);
  });
  const row = h(
    "tr",
    { "data-fraicheur": freshness, "data-groupe": group, "aria-selected": isSelected ? "true" : "false", tabindex: 0 },
    h(
      "td",
      { class: "agent-identite" },
      h("b", {}, node.name),
      h("small", { class: "capte" }, captureLine(node, group)),
      isStation ? capturePointLine(node, state.server?.nodes ?? []) : null,
      h("small", { class: "mono identifiant" }, `${node.nodeId}${node.accM && !node.capturePoint ? `  GPS ±${formatDistance(node.accM)}` : ""}`),
      isStation ? capturePointControls(node, actions) : null,
    ),
    isScreen ? h("td", {}) : currentWork(node, running),
    h(
      "td",
      { class: "ordres-connus" },
      isScreen ? null : orders.length > 0 ? h("ul", {}, ...orders.map((order) => h("li", {}, ORDER_SPECS[order].label))) : h("small", { class: "aide" }, "n'annonce aucun ordre"),
    ),
    h("td", { class: "num signal" }, isScreen ? "" : formatDb(node.rssiDb), isScreen ? null : h("span", { class: "barres", "data-n": signalBars(node), "aria-hidden": "true" })),
    h("td", { class: "fraicheur" }, freshness === "tiede" ? formatAge(node.lastSeenMs) : FRESHNESS_TEXT[freshness]),
    h("td", { class: "agent-action" }, isScreen ? null : launch),
  );
  const select = () => {
    actions.focus(node);
  };
  row.addEventListener("click", select);
  row.addEventListener("keydown", (event) => {
    if (event.target === row && (event.key === "Enter" || event.key === " ")) {
      event.preventDefault();
      select();
    }
  });
  return row;
}

export function agentRoster(store: AppStore, actions: RosterActions): HTMLElement {
  const groups = h("div", { class: "groupes-agents" });
  const empty = h("p", { class: "vide" }, "Aucun agent connecté. Ouvre l'app sur un téléphone ou un PC et choisis ce qu'il est, ou ajoute des agents dans le panneau Simulation de la carte.");
  const lostToggle = h("button", { type: "button", class: "perdus-bascule" });
  const root = h("section", { class: "effectif", "aria-label": "Agents" }, h("h2", {}, "Agents sur le terrain"), groups, empty, lostToggle);
  let lastKey = "";
  let isShowingLost = false;
  lostToggle.addEventListener("click", () => {
    isShowingLost = !isShowingLost;
    lastKey = "";
    render(store.get());
  });

  const render = (state: AppState) => {
    const everyone = state.server?.nodes ?? [];
    const lostCount = everyone.filter(isLongLost).length;
    const shown = isShowingLost ? everyone : everyone.filter((node) => !isLongLost(node));
    lostToggle.hidden = lostCount === 0;
    lostToggle.textContent = isShowingLost ? "Masquer les agents perdus" : `${lostCount} agent(s) perdu(s) depuis plus de 2 min`;
    const orderKey = (state.server?.orders ?? []).map((order) => order.perNode.map((item) => [item.nodeId, item.status, item.progress]));
    const key =
      JSON.stringify([
        shown.map((node) => [node.nodeId, node.agentClass, node.mode, node.taskCenterHz, node.caps?.orders, Math.round(node.rssiDb ?? 0), freshnessOf(node), Math.round(node.lastSeenMs / 5000), node.lat === null, capturePointKey(node)]),
        orderKey,
      ]) + state.selectedNodeId;
    if (key === lastKey) return;
    lastKey = key;
    empty.hidden = shown.some((node) => groupOf(node) !== "ui");
    groups.replaceChildren(
      ...GROUP_ORDER.flatMap((group) => {
        const members = shown.filter((node) => groupOf(node) === group);
        if (members.length === 0) return [];
        const sample = members[0]!;
        const heading = h(
          "h3",
          { class: "groupe-titre" },
          classSymbol(group === "pose" ? null : group, sample.kind === "sim" ? "phone" : sample.kind, false),
          h("span", {}, GROUP_LABELS[group]),
          h("small", {}, String(members.length)),
        );
        const table = h(
          "table",
          { class: "tableau effectif-table" },
          h(
            "thead",
            {},
            h("tr", {}, h("th", {}, "Agent et ce qu'il capte"), h("th", {}, "Tâche en cours"), h("th", {}, "Ordres connus"), h("th", { class: "num" }, "dB"), h("th", {}, "Contact"), h("th", {}, h("span", { class: "visuel-cache" }, "Action"))),
          ),
          h("tbody", {}, ...members.map((node) => agentRow(node, group, state, actions))),
        );
        return [h("section", { class: `groupe-agents${group === "sdr-narrow" ? " en-retrait" : ""}`, "data-groupe": group }, heading, table)];
      }),
    );
  };
  store.subscribe((state, previous) => {
    if (state.server !== previous.server || state.selectedNodeId !== previous.selectedNodeId) render(state);
  });
  render(store.get());
  return root;
}

function capturePointKey(node: NodeState): string {
  const point = node.capturePoint;
  return point ? `${point.name}|${point.markedT}|${point.markedBy}|${point.antennaLabel}|${point.accM}` : "";
}
