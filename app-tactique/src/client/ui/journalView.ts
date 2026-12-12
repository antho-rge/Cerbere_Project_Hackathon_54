import type { JournalEntry } from "../../shared/protocol.ts";
import type { AppStore } from "../state/appState.ts";
import {
  EMPTY_JOURNAL_FILTER,
  entriesFromEvents,
  filterEntries,
  journalCsvUrl,
  journalQuery,
  journalTarget,
  kindLabel,
  kindsOf,
  LEVEL_FILTERS,
  LEVEL_TEXT,
  parseJournal,
  TARGET_TEXT,
  type JournalFilter,
  type JournalTarget,
  type LevelFilter,
} from "../state/journal.ts";
import { apiFetch } from "../state/token.ts";
import { h, markSegment, segmented } from "./dom.ts";
import { formatStamp } from "./format.ts";

const LIMIT = 500;
const REFRESH_MS = 4000;

type Source = { mode: "attente" } | { mode: "serveur"; entries: JournalEntry[]; total: number } | { mode: "etat" } | { mode: "erreur"; reason: string };

function entryItem(entry: JournalEntry, nowT: number, onTarget: (target: JournalTarget) => void): HTMLElement {
  const target = journalTarget(entry);
  const content = [
    h("time", { datetime: new Date(entry.t).toISOString() }, formatStamp(entry.t, nowT)),
    h("span", { class: "niveau" }, LEVEL_TEXT[entry.level] ?? entry.level),
    h("span", { class: "journal-texte" }, entry.text, entry.kind !== "événement" ? h("small", {}, kindLabel(entry.kind)) : null),
    target ? h("span", { class: "journal-cible", "aria-hidden": "true" }, TARGET_TEXT[target.kind]) : null,
  ];
  if (!target) return h("li", { "data-niveau": entry.level }, ...content);
  const item = h("li", { "data-niveau": entry.level, class: "cliquable", tabindex: 0, role: "button", "aria-label": `${entry.text}, ${TARGET_TEXT[target.kind]}` }, ...content);
  item.addEventListener("click", () => onTarget(target));
  item.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onTarget(target);
    }
  });
  return item;
}

export function journalView(store: AppStore, onTarget: (target: JournalTarget) => void): { element: HTMLElement; setActive: (isActive: boolean) => void } {
  let filter: JournalFilter = { ...EMPTY_JOURNAL_FILTER };
  let source: Source = { mode: "attente" };
  let isActive = false;
  let timer: ReturnType<typeof setInterval> | null = null;
  let debounce: ReturnType<typeof setTimeout> | null = null;
  let lastKey = "";
  let request = 0;

  const levels = segmented<LevelFilter>("Niveau", LEVEL_FILTERS, filter.level, (value) => {
    filter = { ...filter, level: value };
    markSegment(levels, value);
    reload();
  });
  const kind = h("select", { "aria-label": "Type d'entrée" }, h("option", { value: "tous" }, "Tous les types"));
  const search = h("input", { type: "search", class: "filtre-texte", placeholder: "Texte, piste, poste, drone", "aria-label": "Chercher dans le journal" });
  const csv = h("a", { class: "lien-csv", href: journalCsvUrl(filter), download: "journal.csv" }, "Exporter en CSV");
  const status = h("p", { class: "registre-compte", role: "status" });
  const list = h("ol", { class: "journal journal-complet" });
  const empty = h("p", { class: "vide" });
  const element = h(
    "section",
    { class: "journal-feuille", "aria-label": "Journal" },
    h("header", { class: "registre-entete" }, h("h2", {}, "Journal"), status, csv),
    h("div", { class: "registre-filtres journal-filtres" }, search, kind, levels),
    list,
    empty,
  );

  const entries = (): JournalEntry[] => {
    if (source.mode === "serveur") return source.entries;
    return filterEntries(entriesFromEvents(store.get().server?.events ?? []), filter);
  };

  const render = () => {
    const shown = entries();
    const nowT = store.get().server?.t ?? Date.now();
    const key = JSON.stringify([source.mode, shown.length, shown[0]?.t, shown[0]?.text, shown.at(-1)?.t, Math.round(nowT / 60_000), source.mode === "erreur" ? source.reason : ""]);
    if (key === lastKey) return;
    lastKey = key;
    csv.hidden = source.mode !== "serveur";
    csv.href = journalCsvUrl(filter);
    const total = source.mode === "serveur" ? source.total : shown.length;
    status.textContent =
      source.mode === "serveur"
        ? `${total} entrée${total > 1 ? "s" : ""}${total > shown.length ? `, ${shown.length} affichées` : ""}, journal du serveur`
        : source.mode === "etat"
          ? `${shown.length} entrée${shown.length > 1 ? "s" : ""}, dernières de la session`
          : source.mode === "erreur"
            ? `Journal du serveur injoignable (${source.reason}), dernières entrées de la session`
            : "";
    const known = source.mode === "serveur" ? kindsOf(source.entries) : kindsOf(entriesFromEvents(store.get().server?.events ?? []));
    const options = ["tous", ...new Set([...known, ...(filter.kind !== "tous" ? [filter.kind] : [])])];
    if (kind.options.length !== options.length || options.some((value, index) => kind.options[index]?.value !== value)) {
      kind.replaceChildren(...options.map((value) => h("option", { value, selected: value === filter.kind }, value === "tous" ? "Tous les types" : kindLabel(value))));
    }
    kind.hidden = options.length <= 2 && filter.kind === "tous";
    empty.hidden = shown.length > 0;
    empty.textContent = source.mode === "attente" ? "Lecture du journal…" : filter.text || filter.level !== "tous" || filter.kind !== "tous" ? "Aucune entrée ne correspond au filtre." : "Journal vide : les détections, alertes et changements de poste s'inscriront ici.";
    list.replaceChildren(...shown.map((entry) => entryItem(entry, nowT, onTarget)));
  };

  const fetchServer = async () => {
    const ticket = ++request;
    try {
      const response = await apiFetch(`/api/journal?${journalQuery(filter, LIMIT)}`, { cache: "no-store" });
      if (ticket !== request) return;
      if (response.status === 404 || response.status === 501) source = { mode: "etat" };
      else if (!response.ok) source = { mode: "erreur", reason: `réponse ${response.status}` };
      else source = { mode: "serveur", ...parseJournal(await response.json()) };
    } catch (error) {
      if (ticket !== request) return;
      source = { mode: "erreur", reason: error instanceof Error ? error.message : "réseau" };
    }
    lastKey = "";
    render();
  };

  const reload = () => {
    if (debounce) clearTimeout(debounce);
    debounce = setTimeout(() => {
      if (source.mode === "etat") {
        lastKey = "";
        render();
        return;
      }
      void fetchServer();
    }, 200);
  };

  search.addEventListener("input", () => {
    filter = { ...filter, text: search.value };
    reload();
  });
  kind.addEventListener("change", () => {
    filter = { ...filter, kind: kind.value };
    reload();
  });
  store.subscribe((state, previous) => {
    if (isActive && source.mode !== "serveur" && state.server?.events !== previous.server?.events) render();
  });

  const setActive = (next: boolean) => {
    if (next === isActive) return;
    isActive = next;
    if (timer) clearInterval(timer);
    timer = null;
    if (!isActive) return;
    void fetchServer();
    timer = setInterval(() => {
      if (source.mode !== "etat") void fetchServer();
    }, REFRESH_MS);
  };
  render();
  return { element, setActive };
}
