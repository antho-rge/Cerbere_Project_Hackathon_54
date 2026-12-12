import { ORDER_KINDS, type OrderKind, type OrderParams, type TrackState } from "../../shared/protocol.ts";
import type { Connection } from "../net/connection.ts";
import { selectedDrone, tracks, type AppState, type AppStore } from "../state/appState.ts";
import { classOf, CLASS_LABELS, POSE_ONLY_LABEL } from "../state/agentClasses.ts";
import {
  eligibility,
  fromFieldValue,
  missingFields,
  ORDER_SPECS,
  orderableAgents,
  suggestedOrder,
  suggestedParams,
  toFieldValue,
  type FieldSpec,
  type OrderContext,
} from "../state/orderModel.ts";
import { trackTitle } from "../map/trackPrecision.ts";
import { h, setText } from "./dom.ts";

export function orderContext(state: AppState): OrderContext {
  const drone = selectedDrone(state);
  const active = tracks(state).filter((track) => track.status !== "lost");
  const droneTrack = drone ? active.find((track) => drone.trackIds.includes(track.trackId)) ?? null : null;
  const track = droneTrack ?? (drone ? null : active.find((item) => item.trackId === state.selectedTrackId) ?? null);
  return { drone, track };
}

function contextText(context: OrderContext): string {
  if (context.drone) return `Valeurs proposées pour le drone ${context.drone.name || context.drone.droneId}${context.track ? `, piste ${trackTitle(context.track)}` : ""}.`;
  if (context.track) return `Valeurs proposées pour la piste ${trackTitle(context.track)}.`;
  return "Aucun drone ni piste choisi : valeurs par défaut sur 2,4 GHz. Choisis un drone dans le registre ou une piste sur la carte pour des valeurs proposées.";
}

function fieldInput(field: FieldSpec, value: string | number | undefined, trackList: TrackState[]): HTMLElement {
  const id = `ordre-champ-${field.key}`;
  if (field.unit === "piste") {
    const select = h("select", { id, name: field.key }, h("option", { value: "" }, "choisir une piste"));
    for (const track of trackList) select.append(h("option", { value: track.trackId, selected: track.trackId === value }, `${trackTitle(track)} (${track.trackId})`));
    if (typeof value === "string" && !trackList.some((track) => track.trackId === value)) select.append(h("option", { value, selected: true }, value));
    return h("label", { class: "champ", for: id }, h("span", {}, field.label), select);
  }
  const isText = field.unit === "texte";
  const input = h("input", {
    id,
    name: field.key,
    type: "text",
    inputmode: isText ? null : "decimal",
    value: toFieldValue(field.unit, value),
    autocomplete: "off",
    spellcheck: "false",
    placeholder: isText ? "aa:bb:cc:dd:ee:ff" : null,
  });
  return h("label", { class: "champ", for: id }, h("span", {}, field.label), input, isText ? null : h("small", { class: "unite" }, field.unit));
}

export function orderForm(store: AppStore, connection: Connection): HTMLElement {
  let order: OrderKind = "watchBand";
  let params: OrderParams = {};
  const checked = new Set<string>();
  let lastDraftT = 0;
  let lastAgentsKey = "";

  const kindSelect = h("select", { id: "ordre-type", name: "ordre" }, ...ORDER_KINDS.map((kind) => h("option", { value: kind }, ORDER_SPECS[kind].label)));
  const summary = h("p", { class: "aide ordre-resume" });
  const context = h("p", { class: "ordre-contexte" });
  const refill = h("button", { type: "button", class: "discret" }, "Reprendre les valeurs proposées");
  const fields = h("div", { class: "ordre-champs" });
  const agents = h("fieldset", { class: "ordre-agents" });
  const status = h("p", { class: "ordre-etat", role: "status" });
  const submit = h("button", { type: "submit", class: "principal" }, "Lancer l'ordre");
  const form = h(
    "form",
    { class: "ordre-formulaire", "aria-label": "Lancer un ordre" },
    h("h2", {}, "Lancer un ordre"),
    h("p", { class: "aide" }, "Tous les ordres sont passifs : écoute seulement."),
    h("label", { class: "champ champ-type", for: "ordre-type" }, h("span", {}, "Ordre"), kindSelect),
    summary,
    context,
    refill,
    fields,
    agents,
    h("div", { class: "ordre-envoi" }, submit, status),
  );

  const readFields = (): OrderParams => {
    const next: OrderParams = {};
    for (const field of ORDER_SPECS[order].fields) {
      const element = fields.querySelector<HTMLInputElement | HTMLSelectElement>(`[name="${field.key}"]`);
      const value = element ? fromFieldValue(field.unit, element.value) : undefined;
      if (value !== undefined) (next as Record<string, string | number>)[field.key] = value;
    }
    return next;
  };

  const renderFields = () => {
    const state = store.get();
    setText(summary, ORDER_SPECS[order].summary);
    setText(context, contextText(orderContext(state)));
    const active = tracks(state).filter((track) => track.status !== "lost");
    fields.replaceChildren(...ORDER_SPECS[order].fields.map((field) => fieldInput(field, params[field.key], active)));
    lastAgentsKey = "";
    renderAgents(state);
  };

  const suggest = () => {
    params = suggestedParams(order, orderContext(store.get()));
    renderFields();
  };

  const renderAgents = (state: AppState) => {
    const all = orderableAgents(state.server?.nodes ?? []).sort((a, b) => Number(eligibility(b, order).isCapable) - Number(eligibility(a, order).isCapable));
    const key = JSON.stringify([order, all.map((node) => [node.nodeId, node.name, node.online, node.caps?.orders]), [...checked]]);
    if (key === lastAgentsKey) return;
    lastAgentsKey = key;
    for (const nodeId of [...checked]) {
      const node = all.find((item) => item.nodeId === nodeId);
      if (!node || !eligibility(node, order).isCapable) checked.delete(nodeId);
    }
    const capableCount = all.filter((node) => eligibility(node, order).isCapable).length;
    const allButton = h("button", { type: "button", class: "discret", disabled: capableCount === 0 }, "Cocher tous les capables");
    allButton.addEventListener("click", () => {
      for (const node of all) if (eligibility(node, order).isCapable) checked.add(node.nodeId);
      lastAgentsKey = "";
      renderAgents(store.get());
    });
    const notes = [
      all.length === 0 ? h("p", { class: "aide" }, "Aucun agent connecté.") : null,
      capableCount === 0 && all.length > 0 ? h("p", { class: "aide" }, "Aucun agent n'annonce cet ordre. Un agent déclare ce qu'il sait faire dans hello.caps.orders.") : null,
    ].filter((note): note is HTMLParagraphElement => note !== null);
    agents.replaceChildren(
      h("legend", {}, `Agents (${capableCount} capable${capableCount > 1 ? "s" : ""} sur ${all.length})`),
      ...notes,
      ...all.map((node) => {
        const verdict = eligibility(node, order);
        const agentClass = classOf(node);
        const box = h("input", { type: "checkbox", value: node.nodeId, disabled: !verdict.isCapable, checked: checked.has(node.nodeId) });
        box.addEventListener("change", () => {
          if (box.checked) checked.add(node.nodeId);
          else checked.delete(node.nodeId);
          updateSubmit();
        });
        return h(
          "label",
          { class: "case agent-case", "data-capable": verdict.isCapable ? "oui" : "non" },
          box,
          h("span", {}, h("b", {}, node.name), h("small", {}, agentClass ? CLASS_LABELS[agentClass] : POSE_ONLY_LABEL), verdict.reason ? h("small", { class: "raison" }, verdict.reason) : null),
        );
      }),
      ...(capableCount > 1 ? [allButton] : []),
    );
    updateSubmit();
  };

  const updateSubmit = () => {
    submit.disabled = checked.size === 0;
  };

  kindSelect.addEventListener("change", () => {
    order = kindSelect.value as OrderKind;
    suggest();
  });
  refill.addEventListener("click", suggest);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    params = readFields();
    const missing = missingFields(order, params);
    if (missing.length > 0) {
      status.textContent = `À remplir : ${missing.map((field) => field.label.toLowerCase()).join(", ")}.`;
      return;
    }
    const nodeIds = [...checked];
    const isSent = connection.control({ action: "issueOrder", nodeIds, order, params });
    status.textContent = isSent ? `Ordre envoyé à ${nodeIds.length} agent${nodeIds.length > 1 ? "s" : ""}. Son état s'affiche dans la liste.` : "Liaison coupée : ordre non envoyé.";
  });

  const applyDraft = (state: AppState) => {
    const draft = state.orderDraft;
    if (!draft || draft.t === lastDraftT) return;
    lastDraftT = draft.t;
    order = draft.order;
    kindSelect.value = order;
    params = draft.params;
    checked.clear();
    for (const nodeId of draft.nodeIds) checked.add(nodeId);
    status.textContent = "";
    renderFields();
  };

  store.subscribe((state, previous) => {
    if (state.orderDraft !== previous.orderDraft) applyDraft(state);
    else if (state.selectedDroneId !== previous.selectedDroneId || state.selectedTrackId !== previous.selectedTrackId) setText(context, contextText(orderContext(state)));
    if (state.server !== previous.server) renderAgents(state);
  });
  order = suggestedOrder(orderContext(store.get()));
  kindSelect.value = order;
  params = suggestedParams(order, orderContext(store.get()));
  renderFields();
  applyDraft(store.get());
  return form;
}
