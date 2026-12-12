import type { AppStore } from "../state/appState.ts";
import { detectAlerts, emptyAlertMemory, overviewCounts, type OverviewCounts, type TacticalAlert } from "../state/overview.ts";
import { h, setText } from "./dom.ts";
import { formatClock } from "./format.ts";

const TOAST_MS = 12_000;
const KIND_TEXT = { nouveau: "Nouveau", approche: "Approche" } as const;

type Figure = { value: HTMLElement; label: HTMLElement; root: HTMLElement };

function figure(): Figure {
  const value = h("b");
  const label = h("span");
  return { value, label, root: h("div", { class: "apercu-chiffre" }, value, label) };
}

const plural = (count: number, one: string, many: string) => (count > 1 ? many : one);

function fillFigures(figures: Record<keyof Omit<OverviewCounts, "stationsTotal">, Figure>, counts: OverviewCounts): void {
  setText(figures.active.value, String(counts.active));
  setText(figures.active.label, plural(counts.active, "drone actif", "drones actifs"));
  setText(figures.confirmed.value, String(counts.confirmed));
  setText(figures.confirmed.label, plural(counts.confirmed, "confirmé", "confirmés"));
  setText(figures.identified.value, String(counts.identified));
  setText(figures.identified.label, plural(counts.identified, "identifié", "identifiés"));
  setText(figures.stationsOnline.value, `${counts.stationsOnline}/${counts.stationsTotal}`);
  setText(figures.stationsOnline.label, "postes en ligne");
  figures.active.root.dataset.chaud = counts.active > 0 ? "oui" : "non";
  figures.stationsOnline.root.dataset.manque = counts.stationsTotal > 0 && counts.stationsOnline < counts.stationsTotal ? "oui" : "non";
}

export function overviewStrip(store: AppStore, onOpen: (alert: TacticalAlert) => void): { element: HTMLElement; toast: HTMLElement } {
  const figures = { active: figure(), confirmed: figure(), identified: figure(), stationsOnline: figure() };
  const lastAlert = h("button", { type: "button", class: "apercu-alerte", hidden: true });
  const element = h(
    "div",
    { class: "apercu", "aria-label": "Vue d'ensemble" },
    h("div", { class: "apercu-chiffres" }, figures.active.root, figures.confirmed.root, figures.identified.root, figures.stationsOnline.root),
    lastAlert,
  );
  const toastKind = h("span", { class: "toast-type" });
  const toastText = h("span", { class: "toast-texte" });
  const toastOpen = h("button", { type: "button", class: "toast-voir" }, "Voir");
  const toastClose = h("button", { type: "button", class: "toast-fermer", "aria-label": "Fermer l'alerte" }, "×");
  const toast = h("div", { class: "toast", role: "alert", hidden: true }, toastKind, toastText, toastOpen, toastClose);
  const memory = emptyAlertMemory();
  let latest: TacticalAlert | null = null;
  let hideTimer: ReturnType<typeof setTimeout> | null = null;

  const showToast = (alert: TacticalAlert) => {
    toast.dataset.type = alert.kind;
    setText(toastKind, KIND_TEXT[alert.kind]);
    setText(toastText, alert.text);
    toast.hidden = false;
    toast.classList.remove("entre");
    void toast.offsetWidth;
    toast.classList.add("entre");
    if (hideTimer) clearTimeout(hideTimer);
    hideTimer = setTimeout(() => (toast.hidden = true), TOAST_MS);
  };
  const openLatest = () => {
    if (latest) onOpen(latest);
    toast.hidden = true;
  };
  toastOpen.addEventListener("click", openLatest);
  lastAlert.addEventListener("click", () => latest && onOpen(latest));
  toastClose.addEventListener("click", () => (toast.hidden = true));

  let countsKey = "";
  store.subscribe((state, previous) => {
    if (state.server === previous.server || !state.server) return;
    const counts = overviewCounts(state.server);
    const key = JSON.stringify(counts);
    if (key !== countsKey) {
      countsKey = key;
      fillFigures(figures, counts);
    }
    const alerts = detectAlerts(memory, state.server);
    const newest = alerts.at(-1);
    if (!newest) return;
    latest = newest;
    lastAlert.hidden = false;
    lastAlert.dataset.type = newest.kind;
    lastAlert.replaceChildren(h("span", {}, `Dernière alerte ${formatClock(newest.t)}`), h("b", {}, newest.text));
    showToast(newest);
  });
  fillFigures(figures, overviewCounts(store.get().server));
  return { element, toast };
}
